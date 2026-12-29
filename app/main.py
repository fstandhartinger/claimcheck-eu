from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import math
import re
import smtplib
import ssl
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Form, HTTPException, Request, Response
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

# Structured metadata-only logger: NEVER log user copy, scanned URLs with query strings, or raw IPs
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("claimcheck")

APP_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(APP_DIR / "templates"))
LEGACY_HOST = "greenclaims.app.mintapis.com"
WORKSPACE_COOKIE = "cc_ws"
INDEXNOW_VERIFICATION = "9cdaa0b5e9854387ad946fdacbdd946d"


class FreeRateLimiter:
    """In-memory salted-hash sliding window limiter with atomic reserve/refund (fixes MA-1!)."""

    def __init__(self, salt: str, text_limit: int, url_limit: int, window_seconds: int) -> None:
        self.salt = salt
        self.text_limit = text_limit
        self.url_limit = url_limit
        self.window_seconds = window_seconds
        # Stores list of (timestamp, reservation_id)
        self._buckets: dict[str, list[tuple[float, str]]] = defaultdict(list)
        self._last_purge: float = time.time()

    def _key(self, ip: str, mode: str) -> str:
        digest = hmac.new(self.salt.encode(), f"{mode}:{ip}".encode(), hashlib.sha256).hexdigest()[:24]
        return f"{mode}:{digest}"

    def _maybe_purge(self, now: float) -> None:
        if now - self._last_purge < 300:
            return
        self._last_purge = now
        cutoff = now - self.window_seconds
        dead = []
        for k, entries in self._buckets.items():
            kept = [e for e in entries if e[0] > cutoff]
            if kept:
                self._buckets[k] = kept
            else:
                dead.append(k)
        for k in dead:
            self._buckets.pop(k, None)

    def reserve(self, ip: str, mode: str, custom_limit: int | None = None, custom_window: int | None = None) -> tuple[bool, str, int]:
        """Atomically reserve one slot BEFORE any await. Returns (allowed, token, retry_after)."""
        now = time.time()
        self._maybe_purge(now)
        window = custom_window if custom_window is not None else self.window_seconds
        limit = custom_limit if custom_limit is not None else (self.url_limit if mode == "url" else self.text_limit)
        k = self._key(ip, mode)
        cutoff = now - window
        recent = [e for e in self._buckets[k] if e[0] > cutoff]
        self._buckets[k] = recent
        if len(recent) >= limit:
            retry_after = max(60, int(recent[0][0] + window - now))
            return False, "", retry_after
        tok = uuid.uuid4().hex[:12]
        recent.append((now, tok))
        self._buckets[k] = recent
        return True, tok, 0

    def refund(self, ip: str, mode: str, tok: str) -> None:
        if not tok:
            return
        k = self._key(ip, mode)
        self._buckets[k] = [e for e in self._buckets.get(k, []) if e[1] != tok]

    def remaining(self, ip: str) -> dict[str, int]:
        now = time.time()
        cutoff = now - self.window_seconds
        out = {}
        for mode, lim in (("text", self.text_limit), ("url", self.url_limit)):
            k = self._key(ip, mode)
            recent = [e for e in self._buckets[k] if e[0] > cutoff]
            self._buckets[k] = recent
            out[mode] = max(0, lim - len(recent))
        return out


class ScanRequest(BaseModel):
    mode: str = Field(default="text", pattern="^(text|url)$")
    text: str | None = Field(default=None)
    url: str | None = Field(default=None, max_length=1000)
    lang: str = Field(default="de", pattern="^(de|en)$")
    client_folder_id: str | None = Field(default=None, max_length=64)
    item_label: str | None = Field(default=None, max_length=120)
    from_workspace: bool = Field(default=False)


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
    text: str = Field(min_length=12, max_length=12000)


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


def _verify_stripe_signature(payload: bytes, sig_header: str, secret: str, tolerance_seconds: int = 300) -> bool:
    if not secret or not sig_header:
        return False
    ts = ""
    sigs: list[str] = []
    for part in sig_header.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k == "t":
            ts = v
        elif k == "v1":
            sigs.append(v)
    if not ts or not sigs:
        return False
    try:
        ts_int = int(ts)
    except ValueError:
        return False
    if abs(time.time() - ts_int) > tolerance_seconds:
        return False
    signed = f"{ts}.".encode("utf-8") + payload
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


def _req_is_en(request: Request, explicit_lang: str = "") -> bool:
    if explicit_lang == "en":
        return True
    if explicit_lang == "de":
        return False
    al = (request.headers.get("accept-language") or "").lower()
    return al.startswith("en") and not al.startswith("de")


def _send_ses_smtp(cfg: Settings, to_addr: str, subject: str, body: str) -> None:
    if any(ch in to_addr for ch in "\r\n ,;<>") or "@" not in to_addr:
        raise ValueError("invalid_recipient")
    msg = EmailMessage()
    msg["From"] = cfg.mail_from
    msg["To"] = to_addr
    msg["Reply-To"] = "info@decisionmodels.io"
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(cfg.ses_smtp_host, cfg.ses_smtp_port, timeout=15) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(cfg.ses_smtp_user, cfg.ses_smtp_password)
        server.send_message(msg)


def create_app(
    settings: Settings | None = None,
    *,
    dm_transport: httpx.AsyncBaseTransport | None = None,
    fetch_transport: httpx.AsyncBaseTransport | None = None,
    stripe_transport: httpx.AsyncBaseTransport | None = None,
    mail_transport: httpx.AsyncBaseTransport | None = None,
    ses_sender: Callable[[str, str, str], None] | None = None,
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async def _retention_loop() -> None:
            delay = 60
            while True:
                await asyncio.sleep(delay)
                delay = 6 * 3600
                try:
                    if cfg.stripe_secret_key:
                        for ws in db.list_live_workspaces():
                            sub = await _fetch_stripe_subscription(ws["stripe_subscription_id"])
                            if sub:
                                new_status = str(sub.get("status") or "canceled")
                                new_plan = _plan_from_subscription(sub)
                                if not new_plan:
                                    new_status = "canceled"
                                db.update_workspace_subscription(ws["id"], status=new_status, plan=new_plan)
                except Exception:
                    logger.warning("retention_reconcile_error")
                try:
                    db.purge_expired_records()
                except Exception:
                    logger.warning("retention_purge_error")

        task = asyncio.create_task(_retention_loop())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title=cfg.app_name, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = cfg
    app.state.db = db
    app.state.limiter = limiter
    app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")

    @app.middleware("http")
    async def legacy_host_redirect(request: Request, call_next):
        """Redirect legacy greenclaims.app.mintapis.com GET/HEAD pages to canonical host (301).

        Keep /api/*, /healthz, /static/*, /favicon.ico, /checkout/*, and /workspace/login
        answering directly on the old host without redirect (DECISIONS dm-apps-own-subdomain-1228).
        """
        host = request.url.hostname
        target_host = cfg.base_url.replace("https://", "").replace("http://", "").split("/", 1)[0].split(":", 1)[0].lower()
        if (
            host == LEGACY_HOST
            and target_host
            and host != target_host
            and request.method in {"GET", "HEAD"}
        ):
            p = request.url.path
            # Old Checkout and magic-link returns can issue a host-only workspace cookie.
            if p == "/workspace" and request.cookies.get(WORKSPACE_COOKIE):
                return await call_next(request)
            bypass = (
                p == "/healthz"
                or p == "/favicon.ico"
                or p == "/workspace/login"
                or p.startswith("/api/")
                or p.startswith("/static/")
                or p.startswith("/checkout/")
            )
            if not bypass:
                qs = f"?{request.url.query}" if request.url.query else ""
                response = RedirectResponse(f"{cfg.base_url}{p}{qs}", status_code=301)
                if p == "/workspace":
                    response.headers["Cache-Control"] = "no-store"
                return response
        return await call_next(request)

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

    def _plan_from_subscription(sub: dict[str, Any]) -> str | None:
        items = (sub.get("items") or {}).get("data") or []
        for it in items:
            pid = (it.get("price") or {}).get("id") or ""
            if pid == cfg.stripe_price_agency:
                return "agency"
            if pid == cfg.stripe_price_shop:
                return "shop"
        return None

    async def _fetch_stripe_subscription(sub_id: str) -> dict[str, Any] | None:
        if not sub_id or not cfg.stripe_secret_key:
            return None
        try:
            async with httpx.AsyncClient(timeout=12.0, transport=stripe_transport) as client:
                r = await client.get(
                    f"https://api.stripe.com/v1/subscriptions/{sub_id}",
                    auth=(cfg.stripe_secret_key, ""),
                )
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            logger.warning("stripe_sub_fetch_error")
        return None

    async def _lookup_stripe_workspace_by_email(raw_email: str) -> dict[str, Any] | None:
        """Case-insensitive Stripe customer + subscription recovery for closed-tab & returning buyers (fixes M-1!)."""
        raw = (raw_email or "").strip()
        norm = raw.lower()
        if not cfg.stripe_secret_key or not norm:
            return None
        try:
            async with httpx.AsyncClient(timeout=15.0, transport=stripe_transport) as client:
                customers_by_id: dict[str, dict[str, Any]] = {}

                # 1) Case-insensitive Stripe Customer Search (live Stripe supports email:'...' case-insensitively)
                if re.fullmatch(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", raw):
                    try:
                        rsch = await client.get(
                            "https://api.stripe.com/v1/customers/search",
                            params={"query": f"email:'{norm}'", "limit": "10"},
                            auth=(cfg.stripe_secret_key, ""),
                        )
                        if rsch.status_code == 200:
                            for c in rsch.json().get("data") or []:
                                # MA-C fix: exact case-insensitive email match prevents Stripe token-substring collisions!
                                if c.get("id") and str(c.get("email") or "").strip().lower() == norm:
                                    customers_by_id[str(c["id"])] = c
                    except httpx.HTTPError:
                        pass

                # 2) Direct /v1/customers?email=... with BOTH exact user casing AND lowercased email
                queries = [raw] if raw == norm else [raw, norm]
                for q_email in queries:
                    rc = await client.get(
                        "https://api.stripe.com/v1/customers",
                        params={"email": q_email, "limit": "10"},
                        auth=(cfg.stripe_secret_key, ""),
                    )
                    if rc.status_code == 200:
                        for c in rc.json().get("data") or []:
                            if c.get("id") and str(c.get("email") or "").strip().lower() == norm:
                                customers_by_id[str(c["id"])] = c

                # Collect matching ClaimCheck EU subscriptions, preferring active/trialing over past_due
                candidates: list[tuple[int, str, str, str, str]] = []
                for cid in customers_by_id:
                    rs = await client.get(
                        "https://api.stripe.com/v1/subscriptions",
                        params={"customer": cid, "status": "all", "limit": "20"},
                        auth=(cfg.stripe_secret_key, ""),
                    )
                    if rs.status_code != 200:
                        continue
                    for sub in rs.json().get("data") or []:
                        status = str(sub.get("status") or "")
                        if status not in {"active", "trialing", "past_due"}:
                            continue
                        plan = _plan_from_subscription(sub)
                        if not plan:
                            continue
                        rank = 0 if status in {"active", "trialing"} else 1
                        candidates.append((rank, cid, str(sub["id"]), plan, status))

                if not candidates:
                    return None
                candidates.sort(key=lambda x: x[0])
                _, best_cid, best_sub_id, best_plan, best_status = candidates[0]
                ws, _ = db.upsert_workspace_from_subscription(
                    stripe_session_id=f"sub_sync_{best_sub_id}",
                    plan=best_plan,
                    stripe_customer_id=best_cid,
                    stripe_subscription_id=best_sub_id,
                    customer_email=norm,
                    subscription_status=best_status,
                    issue_cookie=False,
                )
                return ws
        except httpx.HTTPError:
            logger.warning("stripe_email_lookup_error")
        return None

    async def _verify_workspace(request: Request, *, allow_past_due: bool = False) -> dict[str, Any] | None:
        raw_cookie = request.cookies.get(WORKSPACE_COOKIE, "")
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

        # CR-1: A workspace without a Stripe subscription ID is NEVER active
        sub_id = str(ws.get("stripe_subscription_id") or "").strip()
        if not sub_id:
            return None

        # Periodic live Stripe subscription re-verification
        if cfg.stripe_secret_key and _iso_age_seconds(ws.get("status_checked_at", "")) >= cfg.sub_recheck_seconds:
            sub = await _fetch_stripe_subscription(sub_id)
            if sub:
                new_status = str(sub.get("status") or "canceled")
                new_plan = _plan_from_subscription(sub)
                if not new_plan:
                    new_status = "canceled"
                db.update_workspace_subscription(ws["id"], status=new_status, plan=new_plan)
                ws = db.get_workspace(ws["id"]) or ws

        allowed_statuses = {"active", "trialing", "past_due"} if allow_past_due else {"active", "trialing"}
        if ws.get("subscription_status") not in allowed_statuses:
            return None
        return ws

    def _set_ws_cookie(response: Response, request: Request, ws: dict[str, Any]) -> None:
        token = signer.dumps({"ws_id": ws["id"], "plan": ws["plan"]})
        response.set_cookie(
            key=WORKSPACE_COOKIE,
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
            "mail_configured": bool((cfg.ses_smtp_user and cfg.ses_smtp_password) or cfg.resend_api_key),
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

    @app.api_route(f"/{INDEXNOW_VERIFICATION}.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
    async def indexnow_verification() -> str:
        return INDEXNOW_VERIFICATION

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
        ws = await _verify_workspace(request)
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
        ws = await _verify_workspace(request)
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
        ws = await _verify_workspace(request)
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
        ws = await _verify_workspace(request)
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
        ws = await _verify_workspace(request)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/agb",
            title="B2B-AGB & AVV (Art. 28 DSGVO) | ClaimCheck EU",
            description="Geschäftsbedingungen (B2B) und vollständige Auftragsverarbeitungsvereinbarung (AVV nach Art. 28 DSGVO) für ClaimCheck EU.",
            faqs=[],
            workspace=ws,
        )
        ctx["legal_kind"] = "agb"
        return TEMPLATES.TemplateResponse(request, "legal.html", ctx)

    # ---------- Paid Workspace & Magic-Link Login (fixes CR-1, MA-3, MA-4) ----------

    @app.api_route("/workspace", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def workspace_page(request: Request) -> HTMLResponse:
        ws = await _verify_workspace(request, allow_past_due=True)
        folder_filter = (request.query_params.get("folder") or "").strip()
        try:
            page = max(1, int(request.query_params.get("page") or "1"))
        except ValueError:
            page = 1
        page_size = 100
        clients = db.list_client_folders(ws["id"]) if ws else []
        folder_map = {c["id"]: c["client_name"] for c in clients}
        total_reviews = db.count_review_logs(ws["id"], client_folder_id=folder_filter) if ws else 0
        total_pages = max(1, math.ceil(total_reviews / page_size)) if total_reviews else 1
        if page > total_pages:
            page = total_pages
        offset = (page - 1) * page_size
        reviews = (
            db.list_review_logs(ws["id"], client_folder_id=folder_filter, limit=page_size, offset=offset)
            if ws
            else []
        )
        for r in reviews:
            r["folder_name"] = folder_map.get(r.get("client_folder_id", ""), "Standard-Shop")
            cov_c = int(r.get("coverage_checked") or 0)
            cov_t = int(r.get("coverage_total") or 0)
            is_complete = bool(r.get("coverage_complete", 1))
            is_trunc = bool(r.get("source_truncated", 0))
            if cov_t > 0:
                if is_complete and not is_trunc:
                    r["coverage_label"] = f"Vollständig ({cov_c}/{cov_t})"
                elif is_trunc:
                    r["coverage_label"] = f"Teilprüfung ({cov_c}/{cov_t}, gekürzt)"
                else:
                    r["coverage_label"] = f"Teilprüfung ({cov_c}/{cov_t})"
            else:
                r["coverage_label"] = "Nicht erfasst"
            r["coverage_is_partial"] = (not is_complete) or is_trunc

        showing_from = offset + 1 if reviews else 0
        showing_to = offset + len(reviews)

        ctx = _common_ctx(
            request,
            lang="de",
            path="/workspace",
            title="Shop- & Agentur-Workspace | ClaimCheck EU",
            description="Workspace für EU-EmpCo (2024/825) Prüfungen, Kunden-Ordner, Serien-Batch und Freigabe-Protokolle.",
            faqs=[],
            workspace=ws,
        )
        ctx["clients"] = clients
        ctx["folder_map"] = folder_map
        ctx["folder_filter"] = folder_filter
        ctx["reviews"] = reviews
        ctx["total_reviews"] = total_reviews
        ctx["page"] = page
        ctx["total_pages"] = total_pages
        ctx["showing_from"] = showing_from
        ctx["showing_to"] = showing_to
        ctx["welcome"] = request.query_params.get("welcome") == "1"
        ctx["login_hint"] = request.query_params.get("login") == "1"
        ctx["link_expired"] = request.query_params.get("expired") == "1"
        return TEMPLATES.TemplateResponse(request, "workspace.html", ctx, headers={"Cache-Control": "no-store"})

    @app.get("/workspace/login", response_class=HTMLResponse)
    async def workspace_magic_link_confirm_page(request: Request, token: str = "") -> Response:
        """Render a 1-click POST confirmation page so email link-scanners cannot consume one-time tokens on GET."""
        if not token or not db.peek_magic_link(token):
            return RedirectResponse("/workspace?expired=1", status_code=302)
        ctx = _common_ctx(
            request,
            lang="de",
            path="/workspace/login",
            title="Anmeldung bestätigen | ClaimCheck EU",
            description="Einmal-Anmeldelink für Ihren ClaimCheck EU Workspace bestätigen.",
            faqs=[],
            workspace=None,
        )
        ctx["token"] = token
        return TEMPLATES.TemplateResponse(request, "login_confirm.html", ctx)

    @app.post("/workspace/login")
    async def workspace_consume_magic_link(request: Request, token: str = Form("")) -> Response:
        ws_id = db.consume_magic_link(token.strip())
        if not ws_id:
            return RedirectResponse("/workspace?expired=1", status_code=302)
        ws = db.get_workspace(ws_id)
        if not ws or not ws.get("stripe_subscription_id") or ws.get("subscription_status") not in {"active", "trialing", "past_due"}:
            return RedirectResponse("/workspace?expired=1", status_code=302)
        resp = RedirectResponse("/workspace", status_code=302)
        _set_ws_cookie(resp, request, ws)
        return resp

    @app.post("/api/workspace/magic-link")
    async def workspace_request_magic_link(request: Request, body: MagicLinkRequest) -> JSONResponse:
        raw_email = body.email.strip()
        email = raw_email.lower()
        is_en = body.lang == "en"
        ip = _client_ip(request)

        # Rate-limit magic-link requests: max 3 per 15 min per IP and per email
        ok_ip, _t1, retry_ip = limiter.reserve(ip, "ml_ip", custom_limit=3, custom_window=900)
        ok_em, _t2, retry_em = limiter.reserve(email, "ml_email", custom_limit=3, custom_window=900)
        if not ok_ip or not ok_em:
            ra = max(retry_ip, retry_em, 60)
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(ra)},
                content={
                    "error": (
                        "Too many sign-in link requests. Please wait a few minutes."
                        if is_en
                        else "Zu viele Anfragen für Anmeldelinks. Bitte einige Minuten warten."
                    )
                },
            )

        generic_ok = (
            "If an active ClaimCheck EU subscription exists for this address, a one-time sign-in link (valid 15 min) has been sent."
            if is_en
            else "Falls für diese E-Mail-Adresse ein aktives ClaimCheck-EU-Abo besteht, wurde ein Einmal-Anmeldelink (15 Min. gültig) versendet."
        )

        ws = db.find_workspace_by_email(email)
        if ws and ws.get("stripe_subscription_id"):
            # Verify live Stripe status of existing local workspace first
            sub = await _fetch_stripe_subscription(ws["stripe_subscription_id"])
            if sub:
                st = str(sub.get("status") or "canceled")
                plan = _plan_from_subscription(sub)
                if not plan:
                    st = "canceled"
                db.update_workspace_subscription(ws["id"], status=st, plan=plan)
                ws = db.get_workspace(ws["id"]) or ws

        # M-1 fix: query Stripe whenever no local workspace OR local workspace is not active/trialing (incl. past_due with newer active sub!)
        if not ws or not ws.get("stripe_subscription_id") or ws.get("subscription_status") not in {"active", "trialing"}:
            recovered = await _lookup_stripe_workspace_by_email(raw_email)
            if recovered and (
                not ws
                or ws.get("subscription_status") not in {"active", "trialing", "past_due"}
                or recovered.get("subscription_status") in {"active", "trialing"}
            ):
                ws = recovered

        if not ws or not ws.get("stripe_subscription_id") or ws.get("subscription_status") not in {"active", "trialing", "past_due"}:
            return JSONResponse({"ok": True, "message": generic_ok})

        token = db.create_magic_link(ws["id"], ttl_seconds=900)
        login_url = f"{cfg.base_url}/workspace/login?token={token}"
        subject = "Ihr Einmal-Anmeldelink für ClaimCheck EU" if not is_en else "Your ClaimCheck EU one-time sign-in link"
        body_text = (
            f"Hallo,\n\nhier ist Ihr Einmal-Anmeldelink für Ihren ClaimCheck EU Workspace (15 Minuten gültig):\n\n{login_url}\n\n"
            "Falls Sie diesen Link nicht angefordert haben, können Sie diese E-Mail ignorieren.\n"
            "ClaimCheck EU · productivity-boost.com Betriebs UG (haftungsbeschränkt) & Co. KG"
        )

        if (cfg.ses_smtp_user and cfg.ses_smtp_password) or ses_sender is not None:
            try:
                if ses_sender is not None:
                    ses_sender(email, subject, body_text)
                else:
                    await asyncio.to_thread(_send_ses_smtp, cfg, email, subject, body_text)
            except (smtplib.SMTPException, OSError, ValueError):
                logger.warning("magic_link_mail_ses_error")
        elif cfg.resend_api_key:
            try:
                async with httpx.AsyncClient(timeout=15.0, transport=mail_transport) as client:
                    rm = await client.post(
                        "https://api.resend.com/emails",
                        headers={
                            "Authorization": f"Bearer {cfg.resend_api_key}",
                            "User-Agent": "ClaimCheckEU/1.0",
                            "Content-Type": "application/json",
                        },
                        json={
                            "from": cfg.mail_from,
                            "to": [email],
                            "subject": subject,
                            "text": body_text,
                        },
                    )
                    if rm.status_code >= 400:
                        logger.error("magic_link_mail_rejected status=%d", rm.status_code)
            except httpx.HTTPError:
                logger.warning("magic_link_mail_network_error")

        return JSONResponse({"ok": True, "message": generic_ok})

    @app.post("/api/workspace/logout")
    async def workspace_logout() -> JSONResponse:
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(WORKSPACE_COOKIE)
        return resp

    @app.post("/api/workspace/billing-portal")
    async def workspace_billing_portal(request: Request) -> JSONResponse:
        # Allow past_due subscribers to open Stripe Portal to update payment method or cancel!
        ws = await _verify_workspace(request, allow_past_due=True)
        if not ws or not ws.get("stripe_customer_id"):
            raise HTTPException(status_code=401, detail="Aktives Abo erforderlich.")
        if not cfg.stripe_secret_key:
            raise HTTPException(status_code=503, detail="Stripe ist nicht konfiguriert.")

        return_base = f"https://{LEGACY_HOST}" if request.url.hostname == LEGACY_HOST else cfg.base_url
        data = {
            "customer": ws["stripe_customer_id"],
            "return_url": f"{return_base}/workspace",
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

    # ---------- API: Live EmpCo Scanner (atomic reserve + refund fixes MA-1 & M4!) ----------

    @app.post("/api/scan")
    async def api_scan(request: Request, body: ScanRequest) -> JSONResponse:
        ws_any = await _verify_workspace(request, allow_past_due=True)
        ws = ws_any if (ws_any and ws_any.get("subscription_status") in {"active", "trialing"}) else None
        ip = _client_ip(request)
        is_en = body.lang == "en"

        # m-1 fix: past_due subscribers in /workspace must NOT fall back to anonymous scans pretending to save
        if ws_any and ws_any.get("subscription_status") == "past_due" and (body.from_workspace or body.client_folder_id):
            return JSONResponse(
                status_code=402,
                content={
                    "error": (
                        "Subscription payment is past due — workspace scans are paused. Please update your payment method in the Stripe Billing Portal."
                        if is_en
                        else "Abo-Zahlung überfällig (past_due) — Workspace-Prüfungen sind pausiert. Bitte Zahlungsmethode im Stripe-Kundenportal aktualisieren."
                    ),
                    "code": "subscription_past_due",
                },
            )

        max_claims = cfg.max_claims_free
        free_tok = ""
        ws_reserved = False

        if ws:
            if not db.reserve_workspace_usage(ws["id"], 1):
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
            ws_reserved = True
            max_claims = cfg.max_claims_paid
        else:
            allowed, free_tok, retry_after = limiter.reserve(ip, body.mode)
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

        def _refund() -> None:
            if ws and ws_reserved:
                db.refund_workspace_usage(ws["id"], 1)
            elif free_tok:
                limiter.refund(ip, body.mode, free_tok)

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
            _refund()
            return JSONResponse(status_code=400, content={"error": str(exc), "code": "validation_error"})
        except UrlFetchError as exc:
            _refund()
            return JSONResponse(status_code=422, content={"error": str(exc), "code": "url_fetch_error"})
        except UpstreamUnavailableError as exc:
            _refund()
            logger.warning("scan_upstream_unavailable mode=%s status=%s", body.mode, exc.status_code)
            return JSONResponse(status_code=exc.status_code, content={"error": str(exc), "code": "upstream_unavailable"})
        except Exception:
            _refund()
            logger.exception("scan_unexpected_error mode=%s", body.mode)
            return JSONResponse(
                status_code=500,
                content={"error": "Scan could not be completed." if is_en else "Prüfung konnte nicht abgeschlossen werden.", "code": "internal_error"},
            )

        if ws:
            folders = db.list_client_folders(ws["id"])
            folder_map = {c["id"]: c["client_name"] for c in folders}
            folder_id = body.client_folder_id if (body.client_folder_id in folder_map) else (folders[0]["id"] if folders else "")
            label = (body.item_label or "").strip() or report["source"].get("title") or ("URL-Prüfung" if body.mode == "url" else "Einzeltext-Prüfung")
            cov = report.get("coverage") or {}
            log_row = db.add_review_log(
                workspace_id=ws["id"],
                client_folder_id=folder_id,
                item_label=label,
                source_kind=body.mode,
                high_risk=report["counts"]["high_risk"],
                evidence=report["counts"]["evidence_needed"],
                low_risk=report["counts"]["low_risk"],
                coverage_checked=int(cov.get("checked") or 0),
                coverage_total=int(cov.get("total") or 0),
                coverage_complete=bool(cov.get("complete", True)),
                source_truncated=bool(cov.get("truncated", False)),
            )
            report["review_log_id"] = log_row["id"]
            report["folder_id"] = folder_id
            report["folder_name"] = folder_map.get(folder_id, "Standard-Shop")
            report["updated_at"] = log_row["updated_at"]

        logger.info(
            "scan_completed mode=%s lang=%s claims=%d/%d complete=%s high=%d ev=%d low=%d latency_ms=%d",
            body.mode,
            body.lang,
            report["coverage"]["checked"],
            report["coverage"]["total"],
            report["coverage"]["complete"],
            report["counts"]["high_risk"],
            report["counts"]["evidence_needed"],
            report["counts"]["low_risk"],
            report["engine"]["total_latency_ms"],
        )

        if not ws:
            report["free_remaining"] = limiter.remaining(ip)
        else:
            ws_fresh = db.get_workspace(ws["id"])
            if ws_fresh:
                report["workspace_usage"] = {
                    "plan": ws_fresh["plan"],
                    "used": ws_fresh["used_this_month"],
                    "quota": ws_fresh["monthly_quota"],
                }
        return JSONResponse(status_code=200, content=report)

    # ---------- API: Stripe Checkout (strict CR-1 verification!) ----------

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
        meta = sess.get("metadata") or {}

        # CR-1: Strict validation — reject foreign sessions, one-offs, setup sessions, or unverified acceptances!
        if sess.get("mode") != "subscription":
            return RedirectResponse("/#pricing", status_code=302)
        if meta.get("app") != "claimcheck-eu":
            return RedirectResponse("/#pricing", status_code=302)
        if sess.get("payment_status") not in {"paid", "no_payment_required"}:
            return RedirectResponse("/#pricing", status_code=302)

        acc_id = str(meta.get("acceptance_id") or "")
        if not db.verify_checkout_acceptance(acc_id, sess["id"]):
            return RedirectResponse("/#pricing", status_code=302)

        sub_id = str(sess.get("subscription") or "").strip()
        if not sub_id:
            return RedirectResponse("/#pricing", status_code=302)

        # Verify actual Stripe subscription & derive plan from real Stripe price_id
        sub = await _fetch_stripe_subscription(sub_id)
        if not sub:
            return RedirectResponse("/#pricing", status_code=302)
        sub_status = str(sub.get("status") or "")
        verified_plan = _plan_from_subscription(sub)
        if not verified_plan or sub_status not in {"active", "trialing"}:
            return RedirectResponse("/#pricing", status_code=302)

        customer_email = (sess.get("customer_details") or {}).get("email") or sess.get("customer_email") or ""

        ws, cookie_granted = db.upsert_workspace_from_subscription(
            stripe_session_id=sess["id"],
            plan=verified_plan,
            stripe_customer_id=str(sess.get("customer") or ""),
            stripe_subscription_id=sub_id,
            customer_email=customer_email,
            subscription_status=sub_status,
            issue_cookie=True,
        )
        if not cookie_granted:
            current = await _verify_workspace(request, allow_past_due=True)
            if current and current["id"] == ws["id"]:
                return RedirectResponse("/workspace", status_code=302)
            return RedirectResponse("/workspace?login=1", status_code=302)

        redirect = RedirectResponse("/workspace?welcome=1", status_code=302)
        _set_ws_cookie(redirect, request, ws)
        return redirect

    @app.post("/api/webhooks/stripe")
    async def stripe_webhook(request: Request) -> JSONResponse:
        """Signed Stripe webhook for instant closed-tab provisioning (M-1) & prompt contract-end retention (m-4)."""
        if not cfg.stripe_webhook_secret:
            raise HTTPException(status_code=503, detail="Webhook secret not configured.")
        raw_body = await request.body()
        sig = request.headers.get("stripe-signature", "")
        if not _verify_stripe_signature(raw_body, sig, cfg.stripe_webhook_secret):
            raise HTTPException(status_code=400, detail="Invalid Stripe signature.")

        try:
            event = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc

        etype = str(event.get("type") or "")
        obj = (event.get("data") or {}).get("object") or {}

        if etype == "checkout.session.completed":
            meta = obj.get("metadata") or {}
            if obj.get("mode") == "subscription" and meta.get("app") == "claimcheck-eu":
                sub_id = str(obj.get("subscription") or "").strip()
                if sub_id:
                    sub = await _fetch_stripe_subscription(sub_id)
                    if sub:
                        plan = _plan_from_subscription(sub)
                        status = str(sub.get("status") or "")
                        if plan and status in {"active", "trialing", "past_due"}:
                            email = (obj.get("customer_details") or {}).get("email") or obj.get("customer_email") or ""
                            db.upsert_workspace_from_subscription(
                                stripe_session_id=str(obj.get("id") or f"wh_{sub_id}"),
                                plan=plan,
                                stripe_customer_id=str(obj.get("customer") or ""),
                                stripe_subscription_id=sub_id,
                                customer_email=email,
                                subscription_status=status,
                                issue_cookie=False,
                            )
        elif etype in {"customer.subscription.updated", "customer.subscription.deleted"}:
            sub_id = str(obj.get("id") or "").strip()
            if sub_id:
                ws = db.find_workspace_by_subscription(sub_id)
                if ws:
                    new_status = "canceled" if etype == "customer.subscription.deleted" else str(obj.get("status") or "canceled")
                    new_plan = _plan_from_subscription(obj)
                    if etype == "customer.subscription.updated" and not new_plan:
                        new_status = "canceled"
                    db.update_workspace_subscription(ws["id"], status=new_status, plan=new_plan)

        return JSONResponse({"received": True})

    # ---------- Workspace APIs (with real Shop vs Agency Plan Gating & Folder Support!) ----------

    @app.post("/api/workspace/clients")
    async def workspace_add_client(request: Request, body: ClientFolderCreate) -> JSONResponse:
        is_en = _req_is_en(request)
        ws = await _verify_workspace(request)
        if not ws:
            raise HTTPException(
                status_code=401,
                detail="Active Shop or Agency subscription required." if is_en else "Aktives Shop- oder Agentur-Abo erforderlich.",
            )
        if ws["plan"] != "agency":
            raise HTTPException(
                status_code=403,
                detail="Multi-client folders require the Agency plan (€79/mo net)." if is_en else "Multi-Client-Ordner sind ab dem Agentur-Plan (79 €/Mo netto) verfügbar.",
            )
        folder = db.create_client_folder(ws["id"], body.client_name, body.domain_hint)
        return JSONResponse(folder, status_code=201)

    @app.patch("/api/workspace/reviews/{review_id}")
    async def workspace_update_review(request: Request, review_id: str, body: ReviewStatusUpdate) -> JSONResponse:
        is_en = _req_is_en(request)
        ws = await _verify_workspace(request)
        if not ws:
            raise HTTPException(
                status_code=401,
                detail="Active Shop or Agency subscription required." if is_en else "Aktives Shop- oder Agentur-Abo erforderlich.",
            )
        ok = db.update_review_status(ws["id"], review_id, body.status, body.reviewer_note)
        if not ok:
            raise HTTPException(status_code=404, detail="Review entry not found." if is_en else "Prüfeintrag nicht gefunden.")
        return JSONResponse({"ok": True, "id": review_id, "status": body.status})

    @app.post("/api/workspace/batch-scan")
    async def workspace_batch_scan(request: Request, body: BatchScanRequest) -> JSONResponse:
        is_en = _req_is_en(request, body.lang)
        ws = await _verify_workspace(request)
        if not ws:
            raise HTTPException(
                status_code=401,
                detail="Active Agency subscription required." if is_en else "Aktives Agentur-Abo erforderlich.",
            )
        if ws["plan"] != "agency":
            raise HTTPException(
                status_code=403,
                detail="Series batch scanning is included in the Agency plan (€79/mo net)." if is_en else "Serien-Batch-Prüfungen sind im Agentur-Plan (79 €/Mo netto) enthalten.",
            )
        # Atomic reservation of batch units (fixes MA-1!)
        total_units = len(body.items)
        if not db.reserve_workspace_usage(ws["id"], total_units):
            raise HTTPException(
                status_code=429,
                detail="Monthly workspace quota is insufficient for this batch." if is_en else "Monatskontingent im Workspace reicht für diesen Batch nicht aus.",
            )

        folders = db.list_client_folders(ws["id"])
        folder_map = {c["id"]: c["client_name"] for c in folders}
        folder_id = body.client_folder_id if (body.client_folder_id in folder_map) else (folders[0]["id"] if folders else "")
        folder_name = folder_map.get(folder_id, "Standard-Shop")

        results = []
        failed_units = 0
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
                cov = rep.get("coverage") or {}
                log_row = db.add_review_log(
                    workspace_id=ws["id"],
                    client_folder_id=folder_id,
                    item_label=item.label,
                    source_kind="batch",
                    high_risk=rep["counts"]["high_risk"],
                    evidence=rep["counts"]["evidence_needed"],
                    low_risk=rep["counts"]["low_risk"],
                    coverage_checked=int(cov.get("checked") or 0),
                    coverage_total=int(cov.get("total") or 0),
                    coverage_complete=bool(cov.get("complete", True)),
                    source_truncated=bool(cov.get("truncated", False)),
                )
                results.append(
                    {
                        "ok": True,
                        "label": item.label,
                        "folder_id": folder_id,
                        "folder_name": folder_name,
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
                failed_units += 1
                results.append({"ok": False, "label": item.label, "error": str(exc)})

        if failed_units:
            db.refund_workspace_usage(ws["id"], failed_units)

        ws_fresh = db.get_workspace(ws["id"])
        return JSONResponse(
            {
                "items": results,
                "succeeded": total_units - failed_units,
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
    async def workspace_export_csv(request: Request, folder: str = "") -> Response:
        is_en = _req_is_en(request)
        ws = await _verify_workspace(request, allow_past_due=True)
        if not ws:
            raise HTTPException(
                status_code=401,
                detail="Active Shop or Agency subscription required." if is_en else "Aktives Shop- oder Agentur-Abo erforderlich.",
            )
        clients = db.list_client_folders(ws["id"])
        folder_map = {c["id"]: c["client_name"] for c in clients}
        # M-2 fix: limit=None exports ALL stored entries (complete AVV lit. g export!)
        rows = db.list_review_logs(ws["id"], client_folder_id=folder.strip(), limit=None)
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(["ID", "Kunden-Ordner", "Bezeichnung", "Quelle", "Vollständigkeit", "Hochrisiko", "Beleg fehlt", "Unkritisch", "Status", "Notiz", "Aktualisiert UTC"])
        for r in rows:
            cov_c = int(r.get("coverage_checked") or 0)
            cov_t = int(r.get("coverage_total") or 0)
            is_complete = bool(r.get("coverage_complete", 1))
            is_trunc = bool(r.get("source_truncated", 0))
            if cov_t > 0:
                cov_str = (
                    f"Vollständig ({cov_c}/{cov_t})"
                    if (is_complete and not is_trunc)
                    else f"Teilprüfung ({cov_c}/{cov_t}{', gekürzt' if is_trunc else ''})"
                )
            else:
                cov_str = "Nicht erfasst"
            writer.writerow(
                [
                    csv_safe_cell(r["id"]),
                    csv_safe_cell(folder_map.get(r.get("client_folder_id", ""), "Standard-Shop")),
                    csv_safe_cell(r["item_label"]),
                    csv_safe_cell(r["source_kind"]),
                    csv_safe_cell(cov_str),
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
