from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel, Field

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

    def check_and_consume(self, ip: str, mode: str) -> tuple[bool, int, int]:
        """Returns (allowed, remaining, retry_after_seconds)."""
        now = time.time()
        limit = self.url_limit if mode == "url" else self.text_limit
        k = self._key(ip, mode)
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._buckets[k] if ts > cutoff]
        self._buckets[k] = recent
        if len(recent) >= limit:
            retry_after = max(60, int(recent[0] + self.window_seconds - now))
            return False, 0, retry_after
        recent.append(now)
        self._buckets[k] = recent
        return True, max(0, limit - len(recent)), 0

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


def create_app(
    settings: Settings | None = None,
    *,
    dm_transport: httpx.AsyncBaseTransport | None = None,
    fetch_transport: httpx.AsyncBaseTransport | None = None,
    stripe_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    db = AppDB(cfg.db_path)
    limiter = FreeRateLimiter(
        salt=cfg.rate_limit_salt,
        text_limit=cfg.free_text_limit,
        url_limit=cfg.free_url_limit,
        window_seconds=cfg.free_window_seconds,
    )
    signer = URLSafeSerializer(cfg.session_secret, salt="claimcheck-ws-v1")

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
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self' https://checkout.stripe.com;"
        )
        return response

    def _current_workspace(request: Request) -> dict[str, Any] | None:
        raw_cookie = request.cookies.get("cc_ws", "")
        if not raw_cookie:
            return None
        try:
            payload = signer.loads(raw_cookie)
            ws_id = str(payload.get("ws_id", ""))
            if not ws_id:
                return None
            return db.get_workspace(ws_id)
        except BadSignature:
            return None

    def _common_ctx(request: Request, *, lang: str, path: str, title: str, description: str, faqs: list[dict[str, str]]) -> dict[str, Any]:
        ws = _current_workspace(request)
        canonical = f"{cfg.base_url}{path if path != '/' else '/'}"
        de_alt = f"{cfg.base_url}/"
        en_alt = f"{cfg.base_url}/eu-green-claims-checker"
        if path in SEO_PAGES and lang == "de":
            de_alt = canonical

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

        return {
            "request": request,
            "cfg": cfg,
            "lang": lang,
            "path": path,
            "title": title,
            "description": description,
            "canonical": canonical,
            "de_alt": de_alt,
            "en_alt": en_alt,
            "og_image": f"{cfg.base_url}/static/og-card.png",
            "json_ld_app": json.dumps(json_ld_app, ensure_ascii=False),
            "json_ld_faq": json.dumps(json_ld_faq, ensure_ascii=False) if json_ld_faq else "",
            "examples": EXAMPLES,
            "empco_criteria": EMPCO_CRITERIA,
            "competitor_rows": COMPETITOR_ROWS_EN if lang == "en" else COMPETITOR_ROWS_DE,
            "faqs": faqs,
            "workspace": ws,
            "free_remaining": limiter.remaining(_client_ip(request)),
            "stripe_ready": bool(cfg.stripe_secret_key and cfg.stripe_price_shop and cfg.stripe_price_agency),
        }

    # ---------- Health & SEO Technical ----------

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "model": cfg.dm_model,
            "region": cfg.dm_region,
            "api_configured": bool(cfg.dm_api_key),
            "stripe_configured": bool(cfg.stripe_secret_key),
        }

    @app.get("/robots.txt", response_class=PlainTextResponse)
    async def robots_txt() -> str:
        return (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n"
            "Disallow: /checkout/\n"
            f"Sitemap: {cfg.base_url}/sitemap.xml\n"
        )

    @app.get("/sitemap.xml")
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

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request) -> HTMLResponse:
        ctx = _common_ctx(
            request,
            lang="de",
            path="/",
            title="ClaimCheck EU — Kostenloser EU-EmpCo (2024/825) Greenwashing-Check für Online-Shops & Agenturen",
            description=(
                "Prüfen Sie Produkttexte & Shop-URLs kostenlos ohne Login gegen die geltende EU-EmpCo-Richtlinie (EU) 2024/825. "
                "Sofortiger Claim-für-Claim-Report mit Ampel, EmpCo-Kriterium, EU-TEE (reax-1.5) & CSV-Prüfliste — ab 29 €/Mo netto."
            ),
            faqs=HOME_FAQS_DE,
        )
        ctx["default_tab"] = "text"
        ctx["default_example"] = "de_high_risk"
        return TEMPLATES.TemplateResponse(request, "home.html", ctx)

    async def _render_seo_page(request: Request, route_path: str) -> HTMLResponse:
        page = SEO_PAGES[route_path]
        ctx = _common_ctx(
            request,
            lang=page["lang"],
            path=route_path,
            title=page["title"],
            description=page["description"],
            faqs=page["faqs"],
        )
        ctx["seo_page"] = page
        ctx["default_tab"] = page["default_tab"]
        ctx["default_example"] = page["default_example"]
        return TEMPLATES.TemplateResponse(request, "seo_page.html", ctx)

    @app.get("/de/greenwashing-check-webseite", response_class=HTMLResponse)
    async def seo_greenwashing_webseite(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/greenwashing-check-webseite")

    @app.get("/de/empco-richtlinie-pruefen", response_class=HTMLResponse)
    async def seo_empco_richtlinie(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/empco-richtlinie-pruefen")

    @app.get("/eu-green-claims-checker", response_class=HTMLResponse)
    async def seo_eu_green_claims_en(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/eu-green-claims-checker")

    @app.get("/de/klimaneutral-werbung-pruefen", response_class=HTMLResponse)
    async def seo_klimaneutral_werbung(request: Request) -> HTMLResponse:
        return await _render_seo_page(request, "/de/klimaneutral-werbung-pruefen")

    # ---------- Legal Pages ----------

    @app.get("/impressum", response_class=HTMLResponse)
    async def legal_impressum(request: Request) -> HTMLResponse:
        ctx = _common_ctx(
            request,
            lang="de",
            path="/impressum",
            title="Impressum | ClaimCheck EU",
            description="Impressum gemäß § 5 DDG der productivity-boost.com Betriebs UG (haftungsbeschränkt) & Co. KG für ClaimCheck EU.",
            faqs=[],
        )
        ctx["legal_kind"] = "impressum"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    @app.get("/datenschutz", response_class=HTMLResponse)
    async def legal_datenschutz(request: Request) -> HTMLResponse:
        ctx = _common_ctx(
            request,
            lang="de",
            path="/datenschutz",
            title="Datenschutzerklärung & Zero-Retention (EU-TEE) | ClaimCheck EU",
            description="Datenschutzhinweise nach DSGVO für ClaimCheck EU: EU-TEE Verarbeitung (reax-1.5), Zero-Retention für Prüftexte, Stripe-Abrechnung.",
            faqs=[],
        )
        ctx["legal_kind"] = "datenschutz"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    @app.get("/agb", response_class=HTMLResponse)
    async def legal_agb(request: Request) -> HTMLResponse:
        ctx = _common_ctx(
            request,
            lang="de",
            path="/agb",
            title="AGB & AVV-Hinweis (B2B) | ClaimCheck EU",
            description="Geschäftsbedingungen (B2B) und Hinweise zur Auftragsverarbeitung (AVV/DPA) für ClaimCheck EU — Vorprüf-Werkzeug ohne Rechtsberatung.",
            faqs=[],
        )
        ctx["legal_kind"] = "agb"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    # ---------- Paid Workspace ----------

    @app.get("/workspace", response_class=HTMLResponse)
    async def workspace_page(request: Request) -> HTMLResponse:
        ws = _current_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/workspace",
            title="Multi-Client Workspace & Prüfprotokoll | ClaimCheck EU",
            description="Shop- und Agentur-Workspace für EU-EmpCo (2024/825) Serienprüfungen, Kunden-Ordner und Freigabe-Protokolle.",
            faqs=[],
        )
        ctx["clients"] = db.list_client_folders(ws["id"]) if ws else []
        ctx["reviews"] = db.list_review_logs(ws["id"]) if ws else []
        ctx["welcome"] = request.query_params.get("welcome") == "1"
        return TEMPLATES.TemplateResponse(request, "workspace.html", ctx)

    # ---------- API: Live EmpCo Scanner ----------

    @app.post("/api/scan")
    async def api_scan(request: Request, body: ScanRequest) -> JSONResponse:
        ws = _current_workspace(request)
        ip = _client_ip(request)
        is_en = body.lang == "en"

        remaining_after: dict[str, int] | None = None
        max_claims = cfg.max_claims_free

        if ws:
            if not db.increment_workspace_usage(ws["id"], 1):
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
            allowed, rem, retry_after = limiter.check_and_consume(ip, body.mode)
            if not allowed:
                msg = (
                    f"Free limit reached ({cfg.free_url_limit} URL scan or {cfg.free_text_limit} text checks per 24h without login). Upgrade to Shop (€29/mo) or Agency (€79/mo) for up to 2,500 checks/month."
                    if is_en
                    else f"Kostenloses Tageskontingent erreicht ({cfg.free_url_limit} URL-Scan oder {cfg.free_text_limit} Text-Checks pro 24h ohne Login). Jetzt direkt im Shop-Plan (29 €/Mo netto) oder Agentur-Plan (79 €/Mo netto) weiterprüfen."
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
            remaining_after = limiter.remaining(ip)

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

        # Only store metadata summary (never copy!) if signed-in workspace user explicitly scans inside workspace
        if ws and body.client_folder_id:
            label = body.item_label or (report["source"].get("title") or "Produkttext-Check")
            db.add_review_log(
                workspace_id=ws["id"],
                client_folder_id=body.client_folder_id,
                item_label=label,
                source_kind=body.mode,
                high_risk=report["counts"]["high_risk"],
                evidence=report["counts"]["evidence_needed"],
                low_risk=report["counts"]["low_risk"],
            )

        logger.info(
            "scan_completed mode=%s lang=%s claims=%d high=%d ev=%d low=%d latency_ms=%d",
            body.mode,
            body.lang,
            report["counts"]["total"],
            report["counts"]["high_risk"],
            report["counts"]["evidence_needed"],
            report["counts"]["low_risk"],
            report["engine"]["total_latency_ms"],
        )

        if remaining_after is not None:
            report["free_remaining"] = remaining_after
        if ws:
            ws_fresh = db.get_workspace(ws["id"])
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
                    "Please confirm B2B status and accept the Terms & DPA notice before checkout."
                    if is_en
                    else "Bitte bestätigen Sie den B2B-Status sowie AGB & AVV-Hinweis vor dem Checkout."
                ),
            )
        if not cfg.stripe_secret_key:
            raise HTTPException(status_code=503, detail="Stripe Checkout ist auf dieser Instanz noch nicht aktiviert.")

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
            # Fallback without automatic_tax if Stripe Tax registration isn't enabled for an edge region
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
                detail="Stripe Checkout konnte kurzzeitig nicht gestartet werden. Bitte erneut versuchen.",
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
        ws = db.upsert_workspace(
            stripe_session_id=sess["id"],
            plan=plan,
            stripe_customer_id=str(sess.get("customer") or ""),
        )
        if not _is_internal_traffic(request):
            db.record_funnel_event("checkout_completed", "/checkout/success", "de", plan)

        token = signer.dumps({"ws_id": ws["id"], "plan": ws["plan"]})
        redirect = RedirectResponse("/workspace?welcome=1", status_code=302)
        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        )
        redirect.set_cookie(
            key="cc_ws",
            value=token,
            httponly=True,
            secure=is_https,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return redirect

    # ---------- Workspace APIs ----------

    @app.post("/api/workspace/clients")
    async def workspace_add_client(request: Request, body: ClientFolderCreate) -> JSONResponse:
        ws = _current_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        folder = db.create_client_folder(ws["id"], body.client_name, body.domain_hint)
        return JSONResponse(folder, status_code=201)

    @app.patch("/api/workspace/reviews/{review_id}")
    async def workspace_update_review(request: Request, review_id: str, body: ReviewStatusUpdate) -> JSONResponse:
        ws = _current_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        ok = db.update_review_status(ws["id"], review_id, body.status, body.reviewer_note)
        if not ok:
            raise HTTPException(status_code=404, detail="Prüfeintrag nicht gefunden.")
        return JSONResponse({"ok": True, "id": review_id, "status": body.status})

    @app.post("/api/workspace/batch-scan")
    async def workspace_batch_scan(request: Request, body: BatchScanRequest) -> JSONResponse:
        ws = _current_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        if not db.increment_workspace_usage(ws["id"], len(body.items)):
            raise HTTPException(status_code=429, detail="Monatskontingent im Workspace reicht für diesen Batch nicht aus.")

        results = []
        for item in body.items:
            rep = await run_empco_scan(
                settings=cfg,
                mode="text",
                text=item.text,
                lang=body.lang,
                max_claims=cfg.max_claims_paid,
                dm_transport=dm_transport,
                fetch_transport=fetch_transport,
            )
            log_row = db.add_review_log(
                workspace_id=ws["id"],
                client_folder_id=body.client_folder_id,
                item_label=item.label,
                source_kind="batch",
                high_risk=rep["counts"]["high_risk"],
                evidence=rep["counts"]["evidence_needed"],
                low_risk=rep["counts"]["low_risk"],
            )
            results.append({"label": item.label, "review_id": log_row["id"], "overall": rep["overall"], "counts": rep["counts"], "findings": rep["findings"]})
        return JSONResponse({"items": results})

    @app.get("/api/workspace/export.csv")
    async def workspace_export_csv(request: Request) -> Response:
        ws = _current_workspace(request)
        if not ws:
            raise HTTPException(status_code=401, detail="Aktives Shop- oder Agentur-Abo erforderlich.")
        rows = db.list_review_logs(ws["id"])
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(["ID", "Bezeichnung", "Quelle", "Hochrisiko", "Beleg fehlt", "Unkritisch", "Status", "Notiz", "Aktualisiert UTC"])
        for r in rows:
            writer.writerow([
                r["id"], r["item_label"], r["source_kind"], r["high_risk_count"],
                r["evidence_count"], r["low_risk_count"], r["status"], r["reviewer_note"], r["updated_at"],
            ])
        return Response(
            content=buf.getvalue(),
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
