from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Settings, get_settings
from app.content import (
    COMPETITOR_ROWS_DE,
    COMPETITOR_ROWS_EN,
    EMPCO_CRITERIA,
    EXAMPLES,
    HOME_FAQS_DE,
    HOME_FAQS_EN,
    SEO_PAGES,
)
from app.db import AppDB
from app.scanner import (
    ScanValidationError,
    UpstreamUnavailableError,
    UrlFetchError,
    csv_safe_cell,
    run_empco_scan,
)

# Structured metadata-only logger: NEVER log user copy, URLs with queries, or raw IPs
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("claimcheck")

APP_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(APP_DIR / "templates"))


class FreeRateLimiter:
    """In-memory salted-hash sliding window limiter (no raw IPs stored)."""

    def __init__(self, salt: str, text_limit: int, url_limit: int, window_seconds: int) -> None:
        self.salt = salt
        self.text_limit = text_limit
        self.url_limit = url_limit
        self.window_seconds = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)

    def _key(self, ip: str, mode: str) -> str:
        digest = hmac.new(self.salt.encode(), f"{mode}:{ip}".encode(), hashlib.sha256).hexdigest()[:24]
        return f"{mode}:{digest}"

    def check_allowed(self, ip: str, mode: str) -> tuple[bool, int, int]:
        now = time.time()
        limit = self.url_limit if mode == "url" else self.text_limit
        k = self._key(ip, mode)
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._buckets[k] if ts > cutoff]
        self._buckets[k] = recent
        if len(recent) >= limit:
            retry_after = max(60, int(recent[0] + self.window_seconds - now))
            return False, 0, retry_after
        return True, max(0, limit - len(recent)), 0

    def consume(self, ip: str, mode: str) -> None:
        now = time.time()
        k = self._key(ip, mode)
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._buckets[k] if ts > cutoff]
        recent.append(now)
        self._buckets[k] = recent

    def remaining(self, ip: str) -> dict[str, int]:
        now = time.time()
        cutoff = now - self.window_seconds
        out = {}
        for mode, lim in (("text", self.text_limit), ("url", self.url_limit)):
            k = self._key(ip, mode)
            recent = [ts for ts in self._buckets[k] if ts > cutoff]
            self._buckets[k] = recent
            out[mode] = max(0, lim - len(recent))
        return out


class ScanRequest(BaseModel):
    mode: str = Field(default="text", pattern="^(text|url)$")
    text: str | None = Field(default=None, max_length=15000)
    url: str | None = Field(default=None, max_length=1000)
    lang: str = Field(default="de", pattern="^(de|en)$")
    client_folder_id: str | None = Field(default=None, max_length=64)
    item_label: str | None = Field(default=None, max_length=120)


class CheckoutRequest(BaseModel):
    plan: str = Field(pattern="^(shop|agency)$")
    lang: str = Field(default="de", pattern="^(de|en)$")
    b2b_confirmed: bool
    terms_accepted: bool


class MagicLinkRequest(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    lang: str = Field(default="de", pattern="^(de|en)$")


class FunnelEventRequest(BaseModel):
    event_name: str = Field(pattern="^(page_view|scan_started|scan_completed|export_clicked|checkout_clicked|example_clicked)$")
    page_path: str = Field(default="/", max_length=120)
    lang: str = Field(default="de", pattern="^(de|en)$")
    plan: str = Field(default="", max_length=32)


class ClientFolderCreate(BaseModel):
    client_name: str = Field(min_length=2, max_length=80)
    domain_hint: str = Field(default="", max_length=120)


class ReviewStatusUpdate(BaseModel):
    status: str = Field(pattern="^(open|legal_review|approved|revised)$")
    reviewer_note: str = Field(default="", max_length=240)


class BatchScanItem(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=12, max_length=8000)


class BatchScanRequest(BaseModel):
    client_folder_id: str = Field(default="", max_length=64)
    lang: str = Field(default="de", pattern="^(de|en)$")
    items: list[BatchScanItem] = Field(min_length=1, max_length=10)


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_internal_traffic(request: Request) -> bool:
    if request.query_params.get("internal") == "1":
        return True
    if request.headers.get("x-internal-test") == "1" or request.headers.get("x-claimcheck-internal") == "1":
        return True
    return False


def _is_https(request: Request) -> bool:
    return (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )


def _iso_age_seconds(iso_str: str) -> float:
    if not iso_str:
        return 1e9
    try:
        dt = datetime.strptime(iso_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except ValueError:
        return 1e9


def create_app(
    settings: Settings | None = None,
    *,
    dm_transport: httpx.AsyncBaseTransport | None = None,
    fetch_transport: httpx.AsyncBaseTransport | None = None,
    stripe_transport: httpx.AsyncBaseTransport | None = None,
    mail_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    db = AppDB(cfg.db_path, database_url=cfg.database_url)
    limiter = FreeRateLimiter(
        salt=cfg.rate_limit_salt,
        text_limit=cfg.free_text_limit,
        url_limit=cfg.free_url_limit,
        window_seconds=cfg.free_window_seconds,
    )
    signer = URLSafeSerializer(cfg.session_secret, salt="claimcheck-ws-v2")

    app = FastAPI(title=cfg.app_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = cfg
    app.state.db = db
    app.state.limiter = limiter
    app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if _is_https(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self' https://checkout.stripe.com https://billing.stripe.com;"
        )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def custom_http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
        if exc.status_code == 404 and not request.url.path.startswith("/api/"):
            ctx = _common_ctx(
                request,
                lang="de",
                path=request.url.path,
                title="Seite nicht gefunden (404) | ClaimCheck EU",
                description="Die angeforderte Seite wurde auf ClaimCheck EU nicht gefunden.",
                faqs=[],
                workspace=None,
            )
            return TEMPLATES.TemplateResponse(request, "404.html", ctx, status_code=404)
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    async def _verify_active_workspace(request: Request) -> dict[str, Any] | None:
        raw_cookie = request.cookies.get("cc_ws", "")
        if not raw_cookie:
            return None
        try:
            payload = signer.loads(raw_cookie)
            ws_id = str(payload.get("ws_id", ""))
            if not ws_id:
                return None
        except BadSignature:
            return None

        ws = db.get_workspace(ws_id)
        if not ws:
            return None

        # Periodic live Stripe subscription re-verification (fixes C3: canceled/past_due revoked!)
        sub_id = ws.get("stripe_subscription_id", "")
        if sub_id and cfg.stripe_secret_key and _iso_age_seconds(ws.get("status_checked_at", "")) >= cfg.sub_recheck_seconds:
            try:
                async with httpx.AsyncClient(timeout=12.0, transport=stripe_transport) as client:
                    r = await client.get(
                        f"https://api.stripe.com/v1/subscriptions/{sub_id}",
                        auth=(cfg.stripe_secret_key, ""),
                    )
                if r.status_code == 200:
                    sub = r.json()
                    new_status = str(sub.get("status") or "canceled")
                    # Detect plan upgrades/downgrades via price ID
                    items = ((sub.get("items") or {}).get("data") or [])
                    price_id = ((items[0].get("price") or {}).get("id") if items else "") or ""
                    new_plan = "agency" if price_id == cfg.stripe_price_agency else ("shop" if price_id == cfg.stripe_price_shop else None)
                    db.update_workspace_subscription(ws["id"], status=new_status, plan=new_plan)
                    ws = db.get_workspace(ws["id"]) or ws
            except httpx.HTTPError:
                logger.warning("stripe_sub_recheck_network_error")

        if ws.get("subscription_status") not in {"active", "trialing"}:
            return None
        return ws

    def _set_ws_cookie(response: Response, request: Request, ws: dict[str, Any]) -> None:
        token = signer.dumps({"ws_id": ws["id"], "plan": ws["plan"]})
        response.set_cookie(
            key="cc_ws",
            value=token,
            httponly=True,
            secure=_is_https(request),
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )

    def _common_ctx(
        request: Request,
        *,
        lang: str,
        path: str,
        title: str,
        description: str,
        faqs: list[dict[str, str]],
        workspace: dict[str, Any] | None,
    ) -> dict[str, Any]:
        canonical = f"{cfg.base_url}{path if path != '/' else '/'}"
        # Reciprocal hreflang ONLY between the true DE/EN pair (/ <-> /eu-green-claims-checker)
        has_hreflang = path in {"/", "/eu-green-claims-checker"}

        json_ld_app = {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": "ClaimCheck EU",
            "applicationCategory": "BusinessApplication",
            "operatingSystem": "Web",
            "url": canonical,
            "inLanguage": lang,
            "description": description,
            "offers": [
                {"@type": "Offer", "name": "Free Instant Check", "price": "0", "priceCurrency": "EUR"},
                {"@type": "Offer", "name": "Shop Plan", "price": "29", "priceCurrency": "EUR", "priceSpecification": {"@type": "UnitPriceSpecification", "price": "29", "priceCurrency": "EUR", "billingDuration": "P1M"}},
                {"@type": "Offer", "name": "Agency Plan", "price": "79", "priceCurrency": "EUR", "priceSpecification": {"@type": "UnitPriceSpecification", "price": "79", "priceCurrency": "EUR", "billingDuration": "P1M"}},
            ],
            "provider": {
                "@type": "Organization",
                "name": "productivity-boost.com Betriebs UG (haftungsbeschränkt) & Co. KG",
                "url": cfg.base_url,
            },
        }
        json_ld_faq = None
        if faqs:
            json_ld_faq = {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": f["q"],
                        "acceptedAnswer": {"@type": "Answer", "text": f["a"]},
                    }
                    for f in faqs
                ],
            }

        default_folder_id = ""
        if workspace:
            folders = db.list_client_folders(workspace["id"])
            if folders:
                default_folder_id = folders[0]["id"]

        return {
            "request": request,
            "cfg": cfg,
            "lang": lang,
            "path": path,
            "title": title,
            "description": description,
            "canonical": canonical,
            "has_hreflang": has_hreflang,
            "de_alt": f"{cfg.base_url}/",
            "en_alt": f"{cfg.base_url}/eu-green-claims-checker",
            "og_image": f"{cfg.base_url}/static/og-card.png",
            "json_ld_app": json.dumps(json_ld_app, ensure_ascii=False),
            "json_ld_faq": json.dumps(json_ld_faq, ensure_ascii=False) if json_ld_faq else "",
            "examples": EXAMPLES,
            "empco_criteria": EMPCO_CRITERIA,
            "competitor_rows": COMPETITOR_ROWS_EN if lang == "en" else COMPETITOR_ROWS_DE,
            "faqs": faqs,
            "workspace": workspace,
            "default_folder_id": default_folder_id,
            "free_remaining": limiter.remaining(_client_ip(request)),
            "stripe_ready": bool(cfg.stripe_secret_key and cfg.stripe_price_shop and cfg.stripe_price_agency),
        }

    # ---------- Health & SEO Technical ----------

    @app.api_route("/healthz", methods=["GET", "HEAD"])
    async def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "model": cfg.dm_model,
            "region": cfg.dm_region,
            "storage": "postgres" if db.is_pg else "sqlite",
            "api_configured": bool(cfg.dm_api_key),
            "stripe_configured": bool(cfg.stripe_secret_key),
            "mail_configured": bool(cfg.resend_api_key),
        }

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    async def favicon_ico() -> RedirectResponse:
        return RedirectResponse("/static/favicon.svg", status_code=302)

    @app.api_route("/robots.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
    async def robots_txt() -> str:
        return (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n"
            "Disallow: /checkout/\n"
            "Disallow: /workspace/login\n"
            f"Sitemap: {cfg.base_url}/sitemap.xml\n"
        )

    @app.api_route("/sitemap.xml", methods=["GET", "HEAD"])
    async def sitemap_xml() -> Response:
        urls = [
            ("/", "1.0", "weekly"),
            ("/de/greenwashing-check-webseite", "0.95", "weekly"),
            ("/de/empco-richtlinie-pruefen", "0.95", "weekly"),
            ("/eu-green-claims-checker", "0.95", "weekly"),
            ("/de/klimaneutral-werbung-pruefen", "0.95", "weekly"),
            ("/impressum", "0.3", "monthly"),
            ("/datenschutz", "0.3", "monthly"),
            ("/agb", "0.3", "monthly"),
        ]
        items = []
        for path, prio, freq in urls:
            loc = f"{cfg.base_url}{path}"
            items.append(
                f"  <url>\n"
                f"    <loc>{loc}</loc>\n"
                f"    <lastmod>2026-12-28</lastmod>\n"
                f"    <changefreq>{freq}</changefreq>\n"
                f"    <priority>{prio}</priority>\n"
                f"  </url>"
            )
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(items)
            + "\n</urlset>\n"
        )
        return Response(content=xml, media_type="application/xml; charset=utf-8")

    # ---------- Primary SSR Pages ----------

    @app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def home(request: Request) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/",
            title="ClaimCheck EU — Kostenloser EU-EmpCo Greenwashing-Check",
            description=(
                "Darf Ihr Shop noch „klimaneutral“ oder „nachhaltig“ schreiben? Produkttexte & Shop-URLs kostenlos gegen EU-EmpCo (2024/825) prüfen — EU-TEE, CSV-Export."
            ),
            faqs=HOME_FAQS_DE,
            workspace=ws,
        )
        ctx["default_tab"] = "text"
        ctx["default_example"] = "de_high_risk"
        return TEMPLATES.TemplateResponse(request, "home.html", ctx)

    async def _render_seo_page(request: Request, route_path: str) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        page = SEO_PAGES[route_path]
        ctx = _common_ctx(
            request,
            lang=page["lang"],
            path=route_path,
            title=page["title"],
            description=page["description"],
            faqs=page["faqs"],
            workspace=ws,
        )
        ctx["seo_page"] = page
        ctx["default_tab"] = page["default_tab"]
        ctx["default_example"] = page["default_example"]
        return TEMPLATES.TemplateResponse(request, "seo_page.html", ctx)

    @app.api_route("/de/greenwashing-check-webseite", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def seo_greenwashing_webseite(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/greenwashing-check-webseite")

    @app.api_route("/de/empco-richtlinie-pruefen", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def seo_empco_richtlinie(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/empco-richtlinie-pruefen")

    @app.api_route("/eu-green-claims-checker", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def seo_eu_green_claims_en(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/eu-green-claims-checker")

    @app.api_route("/de/klimaneutral-werbung-pruefen", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def seo_klimaneutral_werbung(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/klimaneutral-werbung-pruefen")

    # ---------- Legal Pages ----------

    @app.api_route("/impressum", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def legal_impressum(request: Request) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/impressum",
            title="Impressum | ClaimCheck EU",
            description="Impressum gemäß § 5 DDG der productivity-boost.com Betriebs UG (haftungsbeschränkt) & Co. KG für ClaimCheck EU.",
            faqs=[],
            workspace=ws,
        )
        ctx["legal_kind"] = "impressum"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    @app.api_route("/datenschutz", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def legal_datenschutz(request: Request) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/datenschutz",
            title="Datenschutz & Zero-Retention (EU-TEE) | ClaimCheck EU",
            description="Datenschutzerklärung nach DSGVO für ClaimCheck EU: Hetzner-Hosting, EU-TEE (reax-1.5), Zero-Retention, Stripe-Abrechnung & Speicherfristen.",
            faqs=[],
            workspace=ws,
        )
        ctx["legal_kind"] = "datenschutz"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    @app.api_route("/agb", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def legal_agb(request: Request) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/agb",
            title="B2B-AGB & AVV (Art. 28 DSGVO) | ClaimCheck EU",
            description="Geschäftsbedingungen (B2B) und Auftragsverarbeitungsvereinbarung (AVV nach Art. 28 DSGVO) für ClaimCheck EU.",
            faqs=[],
            workspace=ws,
        )
        ctx["legal_kind"] = "agb"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    # ---------- Paid Workspace & Magic-Link Login ----------

    @app.api_route("/workspace", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def workspace_page(request: Request) -> HTMLResponse:
        ws = await _verify_active_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/workspace",
            title="Shop- & Agentur-Workspace | ClaimCheck EU",
            description="Workspace für EU-EmpCo (2024/825) Prüfungen, Kunden-Ordner, Serien-Batch und Freigabe-Protokolle.",
            faqs=[],
            workspace=ws,
        )
        ctx["clients"] = db.list_client_folders(ws["id"]) if ws else []
        ctx["reviews"] = db.list_review_logs(ws["id"]) if ws else []
        ctx["welcome"] = request.query_params.get("welcome") == "1"
        ctx["login_hint"] = request.query_params.get("login") == "1"
        ctx["link_expired"] = request.query_params.get("expired") == "1"
        return TEMPLATES.TemplateResponse(request, "workspace.html", ctx)

    @app.get("/workspace/login")
    async def workspace_consume_magic_link(request: Request, token: str = "") -> Response:
        ws_id = db.consume_magic_link(token)
        if not ws_id:
            return RedirectResponse("/workspace?expired=1", status_code=302)
        ws = db.get_workspace(ws_id)
        if not ws or ws.get("subscription_status") not in {"active", "trialing"}:
            return RedirectResponse("/workspace?expired=1", status_code=302)
        resp = RedirectResponse("/workspace", status_code=302)
        _set_ws_cookie(resp, request, ws)
        return resp

    @app.post("/api/workspace/magic-link")
    async def workspace_request_magic_link(request: Request, body: MagicLinkRequest) -> JSONResponse:
        email = body.email.strip().lower()
        is_en = body.lang == "en"
        # Generic response prevents email enumeration
        generic_ok = (
            "If an active ClaimCheck EU subscription exists for this address, a one-time sign-in link (valid 15 min) has been sent."
            if is_en
            else "Falls für diese E-Mail-Adresse ein aktives ClaimCheck-EU-Abo besteht, wurde ein Einmal-Anmeldelink (15 Min. gültig) versendet."
        )
        ws = db.find_workspace_by_email(email)
        if not ws or ws.get("subscription_status") not in {"active", "trialing"}:
            return JSONResponse({"ok": True, "message": generic_ok})

        # Verify current Stripe subscription status before mailing a login link
        if ws.get("stripe_subscription_id") and cfg.stripe_secret_key:
            try:
                async with httpx.AsyncClient(timeout=12.0, transport=stripe_transport) as client:
                    r = await client.get(
                        f"https://api.stripe.com/v1/subscriptions/{ws['stripe_subscription_id']}",
                        auth=(cfg.stripe_secret_key, ""),
                    )
                if r.status_code == 200:
                    st = str(r.json().get("status") or "canceled")
                    db.update_workspace_subscription(ws["id"], status=st)
                    if st not in {"active", "trialing"}:
                        return JSONResponse({"ok": True, "message": generic_ok})
            except httpx.HTTPError:
                pass

        token = db.create_magic_link(ws["id"], ttl_seconds=900)
        login_url = f"{cfg.base_url}/workspace/login?token={token}"

        if cfg.resend_api_key:
            try:
                async with httpx.AsyncClient(timeout=15.0, transport=mail_transport) as client:
                    await client.post(
                        "https://api.resend.com/emails",
                        headers={
                            "Authorization": f"Bearer {cfg.resend_api_key}",
                            "User-Agent": "ClaimCheckEU/1.0",
                            "Content-Type": "application/json",
                        },
                        json={
                            "from": cfg.mail_from,
                            "to": [email],
                            "subject": "Ihr Einmal-Anmeldelink für ClaimCheck EU" if not is_en else "Your ClaimCheck EU one-time sign-in link",
                            "text": (
                                f"Hallo,\n\nhier ist Ihr Einmal-Anmeldelink für Ihren ClaimCheck EU Workspace (15 Minuten gültig):\n\n{login_url}\n\n"
                                "Falls Sie diesen Link nicht angefordert haben, können Sie diese E-Mail ignorieren.\n"
                                "ClaimCheck EU · productivity-boost.com Betriebs UG (haftungsbeschränkt) & Co. KG"
                            ),
                        },
                    )
            except httpx.HTTPError:
                logger.warning("magic_link_mail_failed")

        return JSONResponse({"ok": True, "message": generic_ok})

    @app.post("/api/workspace/logout")
    async def workspace_logout() -> JSONResponse:
        resp = JSONResponse({"ok": True})
        resp.delete_cookie("cc_ws")
        return resp

    @app.post("/api/workspace/billing-portal")
    async def workspace_billing_portal(request: Request) -> JSONResponse:
        ws = await _verify_active_workspace(request)
        if not ws or not ws.get("stripe_customer_id"):
            raise HTTPException(status_code=401, detail="Aktives Abo erforderlich.")
        if not cfg.stripe_secret_key:
            raise HTTPException(status_code=503, detail="Stripe ist nicht konfiguriert.")

        data = {
            "customer": ws["stripe_customer_id"],
            "return_url": f"{cfg.base_url}/workspace",
        }
        if cfg.stripe_portal_config:
            data["configuration"] = cfg.stripe_portal_config

        async with httpx.AsyncClient(timeout=20.0, transport=stripe_transport) as client:
            resp = await client.post(
                "https://api.stripe.com/v1/billing_portal/sessions",
                data=data,
                auth=(cfg.stripe_secret_key, ""),
            )
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail="Stripe-Kundenportal konnte kurzzeitig nicht geöffnet werden.")
        return JSONResponse({"portal_url": resp.json()["url"]})

    # ---------- API: Live EmpCo Scanner ----------

    @app.post("/api/scan")
    async def api_scan(request: Request, body: ScanRequest) -> JSONResponse:
        ws = await _verify_active_workspace(request)
        ip = _client_ip(request)
        is_en = body.lang == "en"

        remaining_after: dict[str, int] | None = None
        max_claims = cfg.max_claims_free

        if ws:
            if ws["used_this_month"] + 1 > ws["monthly_quota"]:
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": (
                            "Monthly workspace quota reached. Upgrade to the Agency plan for 2,500 monthly checks."
                            if is_en
                            else "Monatskontingent im Workspace erreicht. Upgrade auf den Agentur-Plan für 2.500 Prüfungen/Monat."
                        ),
                        "code": "workspace_quota_exceeded",
                    },
                )
            max_claims = cfg.max_claims_paid
        else:
            allowed, _rem, retry_after = limiter.check_allowed(ip, body.mode)
            if not allowed:
                msg = (
                    f"Free daily quota reached ({cfg.free_text_limit} text checks & {cfg.free_url_limit} URL scan per 24h without login). Continue right away with Shop (€29/mo net) or Agency (€79/mo net)."
                    if is_en
                    else f"Kostenloses Tageskontingent erreicht ({cfg.free_text_limit} Text-Checks & {cfg.free_url_limit} URL-Scan pro 24h ohne Anmeldung). Jetzt direkt im Shop-Plan (29 €/Mo netto) oder Agentur-Plan (79 €/Mo netto) weiterprüfen."
                )
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                    content={
                        "error": msg,
                        "code": "free_limit_reached",
                        "retry_after_seconds": retry_after,
                        "remaining": limiter.remaining(ip),
                    },
                )

        try:
            report = await run_empco_scan(
                settings=cfg,
                mode=body.mode,
                text=body.text,
                url=body.url,
                lang=body.lang,
                max_claims=max_claims,
                dm_transport=dm_transport,
                fetch_transport=fetch_transport,
            )
        except ScanValidationError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc), "code": "validation_error"})
        except UrlFetchError as exc:
            return JSONResponse(status_code=422, content={"error": str(exc), "code": "url_fetch_error"})
        except UpstreamUnavailableError as exc:
            logger.warning("scan_upstream_unavailable mode=%s status=%s", body.mode, exc.status_code)
            return JSONResponse(status_code=exc.status_code, content={"error": str(exc), "code": "upstream_unavailable"})

        # Consume quota ONLY after a successful real scan (fixes M4!)
        if ws:
            db.increment_workspace_usage(ws["id"], 1)
            folder_id = body.client_folder_id or ""
            if not folder_id:
                folders = db.list_client_folders(ws["id"])
                folder_id = folders[0]["id"] if folders else ""
            label = (body.item_label or "").strip() or report["source"].get("title") or ("URL-Prüfung" if body.mode == "url" else "Einzeltext-Prüfung")
            log_row = db.add_review_log(
                workspace_id=ws["id"],
                client_folder_id=folder_id,
                item_label=label,
                source_kind=body.mode,
                high_risk=report["counts"]["high_risk"],
                evidence=report["counts"]["evidence_needed"],
                low_risk=report["counts"]["low_risk"],
            )
            report["review_log_id"] = log_row["id"]
        else:
            limiter.consume(ip, body.mode)
            remaining_after = limiter.remaining(ip)

        logger.info(
            "scan_completed mode=%s lang=%s claims=%d/%d high=%d ev=%d low=%d latency_ms=%d",
            body.mode,
            body.lang,
            report["coverage"]["checked"],
            report["coverage"]["total"],
            report["counts"]["high_risk"],
            report["counts"]["evidence_needed"],
            report["counts"]["low_risk"],
            report["engine"]["total_latency_ms"],
        )

        if remaining_after is not None:
            report["free_remaining"] = remaining_after
        if ws:
            ws_fresh = db.get_workspace(ws["id"])
            if ws_fresh:
                report["workspace_usage"] = {
                    "plan": ws_fresh["plan"],
                    "used": ws_fresh["used_this_month"],
                    "quota": ws_fresh["monthly_quota"],
                }
        return JSONResponse(status_code=200, content=report)

    # ---------- API: Stripe Checkout (Live B2B Subscriptions) ----------

    @app.post("/api/checkout")
    async def api_checkout(request: Request, body: CheckoutRequest) -> JSONResponse:
        is_en = body.lang == "en"
        if not (body.b2b_confirmed and body.terms_accepted):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Please confirm B2B status and accept the Terms & DPA before checkout."
                    if is_en
                    else "Bitte bestätigen Sie den B2B-Status sowie AGB & AVV vor dem Checkout."
                ),
            )
        if not cfg.stripe_secret_key:
            raise HTTPException(
                status_code=503,
                detail="Stripe Checkout is not enabled on this instance." if is_en else "Stripe Checkout ist auf dieser Instanz nicht aktiviert.",
            )

        price_id = cfg.stripe_price_agency if body.plan == "agency" else cfg.stripe_price_shop
        acc_id = db.record_checkout_acceptance(
            plan=body.plan,
            terms_version=cfg.terms_version,
            dpa_version=cfg.dpa_version,
        )

        cancel_path = "/eu-green-claims-checker#pricing" if is_en else "/#pricing"
        form_data = {
            "mode": "subscription",
            "line_items[0][price]": price_id,
            "line_items[0][quantity]": "1",
            "success_url": f"{cfg.base_url}/checkout/success?session_id={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{cfg.base_url}{cancel_path}",
            "automatic_tax[enabled]": "true",
            "tax_id_collection[enabled]": "true",
            "billing_address_collection": "required",
            "allow_promotion_codes": "true",
            "locale": "en" if is_en else "de",
            "client_reference_id": acc_id,
            "metadata[app]": "claimcheck-eu",
            "metadata[plan]": body.plan,
            "metadata[acceptance_id]": acc_id,
            "metadata[terms_version]": cfg.terms_version,
            "metadata[dpa_version]": cfg.dpa_version,
        }

        async with httpx.AsyncClient(timeout=20.0, transport=stripe_transport) as client:
            resp = await client.post(
                "https://api.stripe.com/v1/checkout/sessions",
                data=form_data,
                auth=(cfg.stripe_secret_key, ""),
            )
            if resp.status_code == 400 and "automatic_tax" in resp.text:
                form_data.pop("automatic_tax[enabled]", None)
                resp = await client.post(
                    "https://api.stripe.com/v1/checkout/sessions",
                    data=form_data,
                    auth=(cfg.stripe_secret_key, ""),
                )

        if resp.status_code >= 400:
            logger.error("stripe_checkout_error status=%d", resp.status_code)
            raise HTTPException(
                status_code=502,
                detail=(
                    "Could not start Stripe Checkout right now. Please try again."
                    if is_en
                    else "Stripe Checkout konnte kurzzeitig nicht gestartet werden. Bitte erneut versuchen."
                ),
            )

        session = resp.json()
        db.update_acceptance_session(acc_id, session.get("id", ""))
        if not _is_internal_traffic(request):
            db.record_funnel_event("checkout_created", "/", body.lang, body.plan)

        return JSONResponse(
            {
                "checkout_url": session["url"],
                "session_id": session["id"],
                "plan": body.plan,
            }
        )

    @app.get("/checkout/success")
    async def checkout_success(request: Request, session_id: str = "") -> Response:
        if not session_id or not cfg.stripe_secret_key:
            return RedirectResponse("/#pricing", status_code=302)

        async with httpx.AsyncClient(timeout=20.0, transport=stripe_transport) as client:
            resp = await client.get(
                f"https://api.stripe.com/v1/checkout/sessions/{session_id}",
                auth=(cfg.stripe_secret_key, ""),
            )
        if resp.status_code != 200:
            return RedirectResponse("/#pricing", status_code=302)

        sess = resp.json()
        if sess.get("payment_status") not in {"paid", "no_payment_required"}:
            return RedirectResponse("/#pricing", status_code=302)

        plan = (sess.get("metadata") or {}).get("plan", "shop")
        if plan not in {"shop", "agency"}:
            plan = "shop"

        customer_email = (sess.get("customer_details") or {}).get("email") or sess.get("customer_email") or ""
        sub_id = str(sess.get("subscription") or "")

        ws, newly_activated = db.activate_workspace_once(
            stripe_session_id=sess["id"],
            plan=plan,
            stripe_customer_id=str(sess.get("customer") or ""),
            stripe_subscription_id=sub_id,
            customer_email=customer_email,
            subscription_status="active",
        )
        # Single-use activation (fixes C3!): if already activated earlier, do not mint cookie to another browser
        if not newly_activated:
            current = await _verify_active_workspace(request)
            if current and current["id"] == ws["id"]:
                return RedirectResponse("/workspace", status_code=302)
            return RedirectResponse("/workspace?login=1", status_code=302)

        if not _is_internal_traffic(request):
            db.record_funnel_event("checkout_completed", "/checkout/success", "de", plan)

        redirect = RedirectResponse("/workspace?welcome=1", status_code=302)
        _set_ws_cookie(redirect, request, ws)
        return redirect

    # ---------- Workspace APIs (with real Shop vs Agency Plan Gating!) ----------

    @app.post("/api/workspace/clients")
    async def workspace_add_client(request: Request, body: ClientFolderCreate) -> JSONResponse:
        ws = await _verify_active_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        if ws["plan"] != "agency":
            raise HTTPException(
                status_code=403,
                detail="Multi-Client-Ordner sind ab dem Agentur-Plan (79 €/Mo netto) verfügbar.",
            )
        folder = db.create_client_folder(ws["id"], body.client_name, body.domain_hint)
        return JSONResponse(folder, status_code=201)

    @app.patch("/api/workspace/reviews/{review_id}")
    async def workspace_update_review(request: Request, review_id: str, body: ReviewStatusUpdate) -> JSONResponse:
        ws = await _verify_active_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        ok = db.update_review_status(ws["id"], review_id, body.status, body.reviewer_note)
        if not ok:
            raise HTTPException(status_code=404, detail="Prüfeintrag nicht gefunden.")
        return JSONResponse({"ok": True, "id": review_id, "status": body.status})

    @app.post("/api/workspace/batch-scan")
    async def workspace_batch_scan(request: Request, body: BatchScanRequest) -> JSONResponse:
        ws = await _verify_active_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Agentur-Abo erforderlich.")
        if ws["plan"] != "agency":
            raise HTTPException(
                status_code=403,
                detail="Serien-Batch-Prüfungen sind im Agentur-Plan (79 €/Mo netto) enthalten.",
            )
        if ws["used_this_month"] + len(body.items) > ws["monthly_quota"]:
            raise HTTPException(status_code=429, detail="Monatskontingent im Workspace reicht für diesen Batch nicht aus.")

        results = []
        succeeded = 0
        for item in body.items:
            try:
                rep = await run_empco_scan(
                    settings=cfg,
                    mode="text",
                    text=item.text,
                    lang=body.lang,
                    max_claims=cfg.max_claims_paid,
                    dm_transport=dm_transport,
                    fetch_transport=fetch_transport,
                )
                db.increment_workspace_usage(ws["id"], 1)
                succeeded += 1
                log_row = db.add_review_log(
                    workspace_id=ws["id"],
                    client_folder_id=body.client_folder_id,
                    item_label=item.label,
                    source_kind="batch",
                    high_risk=rep["counts"]["high_risk"],
                    evidence=rep["counts"]["evidence_needed"],
                    low_risk=rep["counts"]["low_risk"],
                )
                results.append(
                    {
                        "ok": True,
                        "label": item.label,
                        "review_id": log_row["id"],
                        "updated_at": log_row["updated_at"],
                        "overall": rep["overall"],
                        "counts": rep["counts"],
                        "coverage": rep["coverage"],
                        "findings": rep["findings"],
                        "exports": rep["exports"],
                    }
                )
            except (ScanValidationError, UpstreamUnavailableError) as exc:
                results.append({"ok": False, "label": item.label, "error": str(exc)})

        ws_fresh = db.get_workspace(ws["id"])
        return JSONResponse(
            {
                "items": results,
                "succeeded": succeeded,
                "workspace_usage": {
                    "plan": ws_fresh["plan"],
                    "used": ws_fresh["used_this_month"],
                    "quota": ws_fresh["monthly_quota"],
                }
                if ws_fresh
                else None,
            }
        )

    @app.get("/api/workspace/export.csv")
    async def workspace_export_csv(request: Request) -> Response:
        ws = await _verify_active_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        rows = db.list_review_logs(ws["id"])
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(["ID", "Bezeichnung", "Quelle", "Hochrisiko", "Beleg fehlt", "Unkritisch", "Status", "Notiz", "Aktualisiert UTC"])
        for r in rows:
            writer.writerow(
                [
                    csv_safe_cell(r["id"]),
                    csv_safe_cell(r["item_label"]),
                    csv_safe_cell(r["source_kind"]),
                    csv_safe_cell(r["high_risk_count"]),
                    csv_safe_cell(r["evidence_count"]),
                    csv_safe_cell(r["low_risk_count"]),
                    csv_safe_cell(r["status"]),
                    csv_safe_cell(r["reviewer_note"]),
                    csv_safe_cell(r["updated_at"]),
                ]
            )
        return Response(
            content="\ufeff" + buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="claimcheck-eu-pruefprotokoll.csv"'},
        )

    # ---------- Consented Minimal Funnel Telemetry ----------

    @app.post("/api/metrics/event")
    async def api_metrics_event(request: Request, body: FunnelEventRequest) -> JSONResponse:
        if _is_internal_traffic(request):
            return JSONResponse({"recorded": False, "reason": "internal_excluded"})
        db.record_funnel_event(body.event_name, body.page_path, body.lang, body.plan)
        return JSONResponse({"recorded": True})

    return app


app = create_app()
