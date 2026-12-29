from __future__ import annotations

import os
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_name: str = "ClaimCheck EU"
    base_url: str = os.getenv("APP_BASE_URL", "https://claimcheck.decisionmodels.io").rstrip("/")
    dm_api_base: str = os.getenv("DM_API_BASE", "https://api.decisionmodels.io").rstrip("/")
    dm_api_key: str = os.getenv("DM_API_KEY", "").strip()
    dm_model: str = os.getenv("DM_MODEL", "reax-1.5").strip() or "reax-1.5"
    dm_region: str = os.getenv("DM_REGION", "eu").strip() or "eu"
    dm_timeout_seconds: float = float(os.getenv("DM_TIMEOUT_SECONDS", "45"))
    dm_max_concurrency: int = int(os.getenv("DM_MAX_CONCURRENCY", "3"))

    stripe_secret_key: str = os.getenv("STRIPE_SECRET_KEY", "").strip()
    stripe_price_shop: str = os.getenv("STRIPE_PRICE_SHOP", "price_1Urc1pCozVR51OgavueolbkG").strip()
    stripe_price_agency: str = os.getenv("STRIPE_PRICE_AGENCY", "price_1Urc1rCozVR51OgaDP97MCB8").strip()
    stripe_portal_config: str = os.getenv("STRIPE_PORTAL_CONFIG", "bpc_1UrcTRCozVR51OgaaHZTQJaN").strip()
    stripe_webhook_secret: str = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()

    resend_api_key: str = os.getenv("RESEND_API_KEY", "").strip()
    ses_smtp_host: str = os.getenv("SES_SMTP_HOST", "email-smtp.eu-central-1.amazonaws.com").strip() or "email-smtp.eu-central-1.amazonaws.com"
    ses_smtp_port: int = int(os.getenv("SES_SMTP_PORT", "587"))
    ses_smtp_user: str = os.getenv("SES_SMTP_USER", "").strip()
    ses_smtp_password: str = os.getenv("SES_SMTP_PASSWORD", "").strip()
    mail_from: str = os.getenv("MAIL_FROM", "ClaimCheck EU <login@mail.decisionmodels.io>").strip()

    session_secret: str = os.getenv("SESSION_SECRET", "") or secrets.token_hex(32)
    rate_limit_salt: str = os.getenv("RATE_LIMIT_SALT", "") or secrets.token_hex(16)
    database_url: str = os.getenv("DATABASE_URL", "").strip()
    db_path: str = os.getenv("DB_PATH", "/data/claimcheck.db")

    free_text_limit: int = int(os.getenv("FREE_TEXT_LIMIT", "3"))
    free_url_limit: int = int(os.getenv("FREE_URL_LIMIT", "1"))
    free_window_seconds: int = int(os.getenv("FREE_WINDOW_SECONDS", "86400"))
    max_claims_free: int = int(os.getenv("MAX_CLAIMS_FREE", "12"))
    max_claims_paid: int = int(os.getenv("MAX_CLAIMS_PAID", "30"))
    max_text_chars: int = int(os.getenv("MAX_TEXT_CHARS", "12000"))

    sub_recheck_seconds: int = int(os.getenv("SUB_RECHECK_SECONDS", "900"))
    terms_version: str = "CC-B2B-1.2"
    dpa_version: str = "CC-AVV-1.2"


def get_settings() -> Settings:
    return Settings()
