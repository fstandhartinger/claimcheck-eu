from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.scanner import ScanValidationError, csv_safe_cell, segment_candidate_claims, validate_public_url


def _make_dm_mock_transport(status_code: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/systemone"
        assert request.headers.get("S1-Region") == "eu"
        body = json.loads(request.content.decode())
        assert body["model"] == "reax-1.5"
        assert set(body["questions"].keys()) == {"risk_level", "empco_category", "missing_evidence"}

        if status_code != 200:
            return httpx.Response(status_code, json={"error": "capacity_limit"})

        claim = body["state"]["claim_sentence"].lower()
        if "klimaneutral" in claim or "climate neutral" in claim or "co2-neutral" in claim or "co₂-neutral" in claim:
            risk = ("high_risk", 0.94, {"high_risk": 0.94, "evidence_needed": 0.05, "low_risk": 0.01})
            cat = ("offsetting_neutrality", 0.96)
            miss = 0.93
        elif "siegel" in claim or "badge" in claim:
            risk = ("high_risk", 0.91, {"high_risk": 0.91, "evidence_needed": 0.07, "low_risk": 0.02})
            cat = ("sustainability_label", 0.92)
            miss = 0.95
        elif any(w in claim for w in ("nachhaltig", "umweltfreundlich", "eco-friendly", "good for the planet", "climate friendly", "gut für den planeten")):
            risk = ("high_risk", 0.88, {"high_risk": 0.88, "evidence_needed": 0.10, "low_risk": 0.02})
            cat = ("generic_claim", 0.89)
            miss = 0.90
        elif "2030" in claim:
            risk = ("evidence_needed", 0.82, {"high_risk": 0.14, "evidence_needed": 0.82, "low_risk": 0.04})
            cat = ("future_commitment", 0.87)
            miss = 0.86
        else:
            risk = ("low_risk", 0.89, {"high_risk": 0.02, "evidence_needed": 0.09, "low_risk": 0.89})
            cat = ("other_or_factual", 0.90)
            miss = 0.18

        return httpx.Response(
            200,
            headers={"S1-Request-Id": "req_test_eutee_123"},
            json={
                "id": "dec_test_123",
                "model": "reax-1.5",
                "model_version": "reax-1.5-202612",
                "tier": "eu",
                "usage": {"input_tokens": 180, "output_tokens": 0, "decisions": 3},
                "answers": {
                    "risk_level": {"type": "choice", "choice": risk[0], "confidence": risk[1], "probabilities": risk[2]},
                    "empco_category": {"type": "choice", "choice": cat[0], "confidence": cat[1], "probabilities": {cat[0]: cat[1], "other_or_factual": round(1 - cat[1], 3)}},
                    "missing_evidence": {"type": "noul", "noul": miss},
                },
            },
        )

    return httpx.MockTransport(handler)


class _StripeMockState:
    def __init__(self, plan: str = "agency", sub_status: str = "active") -> None:
        self.plan = plan
        self.sub_status = sub_status

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/v1/checkout/sessions":
                return httpx.Response(
                    200,
                    json={"id": "cs_live_test_123", "url": "https://checkout.stripe.com/c/pay/cs_live_test_123"},
                )
            if request.method == "GET" and request.url.path == "/v1/checkout/sessions/cs_live_test_123":
                return httpx.Response(
                    200,
                    json={
                        "id": "cs_live_test_123",
                        "payment_status": "paid",
                        "customer": "cus_test_123",
                        "subscription": "sub_test_123",
                        "customer_details": {"email": "buyer@example.com"},
                        "metadata": {"plan": self.plan},
                    },
                )
            if request.method == "GET" and request.url.path == "/v1/subscriptions/sub_test_123":
                price = "price_1Urc1rCozVR51OgaDP97MCB8" if self.plan == "agency" else "price_1Urc1pCozVR51OgavueolbkG"
                return httpx.Response(
                    200,
                    json={"id": "sub_test_123", "status": self.sub_status, "items": {"data": [{"price": {"id": price}}]}},
                )
            if request.method == "POST" and request.url.path == "/v1/billing_portal/sessions":
                return httpx.Response(200, json={"url": "https://billing.stripe.com/p/session/test_portal"})
            return httpx.Response(404, json={"error": "not_found"})

        return httpx.MockTransport(handler)


def _client(
    tmp_path: Path,
    *,
    dm_status: int = 200,
    free_text_limit: int = 3,
    stripe_state: _StripeMockState | None = None,
    sub_recheck_seconds: int = 900,
) -> tuple[TestClient, Path, list[dict[str, Any]]]:
    db_file = tmp_path / "test.db"
    st = stripe_state or _StripeMockState()
    sent_mails: list[dict[str, Any]] = []

    def mail_handler(request: httpx.Request) -> httpx.Response:
        sent_mails.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={"id": "email_test_1"})

    cfg = Settings(
        dm_api_key="test-key",
        stripe_secret_key="sk_test_dummy",
        resend_api_key="re_test_dummy",
        db_path=str(db_file),
        database_url="",
        free_text_limit=free_text_limit,
        free_url_limit=1,
        sub_recheck_seconds=sub_recheck_seconds,
        base_url="https://greenclaims.app.mintapis.com",
    )
    app = create_app(
        cfg,
        dm_transport=_make_dm_mock_transport(dm_status),
        stripe_transport=st.transport(),
        mail_transport=httpx.MockTransport(mail_handler),
    )
    return TestClient(app), db_file, sent_mails


def test_ssr_seo_hreflang_head_and_404(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    routes = [
        "/",
        "/de/greenwashing-check-webseite",
        "/de/empco-richtlinie-pruefen",
        "/eu-green-claims-checker",
        "/de/klimaneutral-werbung-pruefen",
        "/impressum",
        "/datenschutz",
        "/agb",
        "/workspace",
    ]
    for route in routes:
        r = client.get(route)
        assert r.status_code == 200, f"{route} failed"
        assert client.head(route).status_code == 200
        assert "<title>" in r.text
        assert 'rel="canonical"' in r.text
        assert "application/ld+json" in r.text
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"

    # Reciprocal hreflang ONLY on / and /eu-green-claims-checker
    assert 'hreflang="en"' in client.get("/").text
    assert 'hreflang="de"' in client.get("/eu-green-claims-checker").text
    assert "hreflang=" not in client.get("/de/empco-richtlinie-pruefen").text
    assert "hreflang=" not in client.get("/impressum").text

    # Clean HTML 404 (not raw JSON)
    r404 = client.get("/nonexistent-page-xyz")
    assert r404.status_code == 404
    assert "text/html" in r404.headers["content-type"]
    assert "Seite nicht gefunden" in r404.text

    # Public voice, legal separation, AVV & no unshipped CMS-Export claim
    home_html = client.get("/").text
    assert "2024/825" in home_html
    assert "keine Rechtsberatung" in home_html
    assert "Green-Claims-Richtlinienvorschlag" in home_html
    assert "CMS-Export" not in home_html
    assert 'type="password"' not in home_html
    assert 'id="avv"' in client.get("/agb").text
    assert "Hetzner Online GmbH" in client.get("/datenschutz").text

    # Sitemap and robots
    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200
    for seo_path in [
        "/de/greenwashing-check-webseite",
        "/de/empco-richtlinie-pruefen",
        "/eu-green-claims-checker",
        "/de/klimaneutral-werbung-pruefen",
    ]:
        assert seo_path in sm.text

    rb = client.get("/robots.txt")
    assert rb.status_code == 200
    assert "Sitemap: https://greenclaims.app.mintapis.com/sitemap.xml" in rb.text
    assert client.get("/favicon.ico", follow_redirects=False).status_code == 302


def test_ssrf_and_malformed_url_guard() -> None:
    for bad in [
        "http://127.0.0.1/admin",
        "http://localhost:8000/healthz",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.89.0.1/",
        "file:///etc/passwd",
        "https://example.com:99999/",
        "http://a..b/",
    ]:
        with pytest.raises(ScanValidationError):
            validate_public_url(bad)


def test_all_sentences_evaluated_no_keyword_blindspot_and_abbrev_safe(tmp_path: Path) -> None:
    text = (
        "Unser Sneaker ist z. B. nach Nr. 4c ca. 100 % klimaneutral durch Kompensation. "
        "It is good for the planet. "
        "Unser Versand ist klimafreundlich und CO₂-neutral."
    )
    spans, total = segment_candidate_claims(text, max_claims=12)
    assert total == 3
    assert len(spans) == 3
    assert "z. B." in spans[0].text and "Nr. 4c" in spans[0].text
    assert "good for the planet" in spans[1].text
    assert "CO₂-neutral" in spans[2].text

    # Verify implicit claim WITHOUT keywords is still scored & flagged high_risk!
    client, _, _ = _client(tmp_path)
    r = client.post(
        "/api/scan",
        json={
            "mode": "text",
            "lang": "en",
            "text": "Box made from 85% FSC recycled paper. It is good for the planet.",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["coverage"] == {"checked": 2, "total": 2, "complete": True}
    assert data["counts"]["high_risk"] >= 1


def test_scan_zero_retention_per_se_and_csv_formula_safety(tmp_path: Path) -> None:
    client, db_file, _ = _client(tmp_path)
    secret_phrase = "SUPERUNIQUE_SNEAKER_98765_TEXT"
    r = client.post(
        "/api/scan",
        json={
            "mode": "text",
            "lang": "de",
            "text": f"=SUM(1,1) {secret_phrase}: Unser Schuh ist 100 % klimaneutral dank Kompensation.",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["findings"][0]["per_se_ban"] is True
    assert data["engine"]["tee"] is True
    assert "'=SUM(1,1)" in data["exports"]["csv"]
    assert csv_safe_cell("=HYPERLINK()") == "'=HYPERLINK()"
    assert secret_phrase.encode() not in db_file.read_bytes()


def test_validation_errors_and_503_do_not_burn_quota(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path, free_text_limit=1)
    assert client.post("/api/scan", json={"mode": "text", "lang": "en", "text": "Too short"}).status_code == 400
    assert "12 characters" in client.post("/api/scan", json={"mode": "text", "lang": "en", "text": "Too short"}).json()["error"]
    assert client.post("/api/scan", json={"mode": "url", "lang": "en", "url": "https://example.com:99999/"}).status_code == 400
    assert client.post("/api/scan", json={"mode": "url", "lang": "en", "url": "http://127.0.0.1/"}).status_code == 400

    # Real scan still succeeds, 2nd scan hits 429
    ok = client.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral durch Ausgleich."})
    assert ok.status_code == 200
    r2 = client.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral durch Ausgleich."})
    assert r2.status_code == 429
    assert "retry-after" in {k.lower() for k in r2.headers.keys()}

    # Upstream 503 returns honest 503
    client503, _, _ = _client(tmp_path / "c503", dm_status=503)
    assert client503.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral."}).status_code == 503


def test_single_use_checkout_plan_gating_portal_magic_link_and_revocation(tmp_path: Path) -> None:
    # 1. Shop plan gating (no multi-client / batch, single scan IS logged!)
    shop_state = _StripeMockState(plan="shop", sub_status="active")
    c_shop, _, _ = _client(tmp_path / "shop", stripe_state=shop_state, sub_recheck_seconds=0)
    r_suc = c_shop.get("/checkout/success?session_id=cs_live_test_123", headers={"X-Internal-Test": "1"}, follow_redirects=False)
    assert r_suc.status_code == 302 and r_suc.headers["location"] == "/workspace?welcome=1"

    # Second browser trying same success URL does NOT get cookie! (C3 single-use!)
    c_other = TestClient(c_shop.app)
    r_reuse = c_other.get("/checkout/success?session_id=cs_live_test_123", follow_redirects=False)
    assert r_reuse.status_code == 302 and r_reuse.headers["location"] == "/workspace?login=1"
    assert "cc_ws=" not in r_reuse.headers.get("set-cookie", "")

    # Shop plan single scan logs to review_logs (M7!)
    r_scan = c_shop.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Sneaker ist 100 % klimaneutral.", "item_label": "Shop-SKU-1"})
    assert r_scan.status_code == 200 and r_scan.json().get("review_log_id")
    assert "Shop-SKU-1" in c_shop.get("/api/workspace/export.csv").text

    # Shop plan is blocked from Agency features (403)
    assert c_shop.post("/api/workspace/clients", json={"client_name": "Extra Client"}).status_code == 403
    assert c_shop.post("/api/workspace/batch-scan", json={"items": [{"label": "A", "text": "100 % klimaneutral durch Kompensation."}]}).status_code == 403

    # Stripe billing portal works
    r_portal = c_shop.post("/api/workspace/billing-portal")
    assert r_portal.status_code == 200 and r_portal.json()["portal_url"].startswith("https://billing.stripe.com/")

    # Subscription canceled -> access immediately revoked on next check!
    shop_state.sub_status = "canceled"
    assert c_shop.get("/api/workspace/export.csv").status_code == 401

    # 2. Agency plan + Magic-Link cross-device re-login + batch returns full findings
    ag_state = _StripeMockState(plan="agency", sub_status="active")
    c_ag, _, mails = _client(tmp_path / "ag", stripe_state=ag_state)
    assert c_ag.get("/checkout/success?session_id=cs_live_test_123", follow_redirects=False).status_code == 302

    # Request magic link -> mail sent with single-use token -> second client logs in
    assert c_ag.post("/api/workspace/magic-link", json={"email": "buyer@example.com"}).status_code == 200
    assert len(mails) == 1
    body_txt = mails[0]["text"]
    token = body_txt.split("token=")[1].split()[0]
    c_dev2 = TestClient(c_ag.app)
    r_ml = c_dev2.get(f"/workspace/login?token={token}", follow_redirects=False)
    assert r_ml.status_code == 302 and "cc_ws=" in r_ml.headers.get("set-cookie", "")
    # Reusing same magic link fails
    assert c_dev2.get(f"/workspace/login?token={token}", follow_redirects=False).headers["location"] == "/workspace?expired=1"

    # Agency client folder + batch returns FULL findings & CSV exports
    r_cl = c_dev2.post("/api/workspace/clients", json={"client_name": "AlpenOutdoor GmbH", "domain_hint": "alpenoutdoor.de"})
    assert r_cl.status_code == 201
    r_batch = c_dev2.post(
        "/api/workspace/batch-scan",
        json={
            "client_folder_id": r_cl.json()["id"],
            "items": [{"label": "SKU-1", "text": "Unser Rucksack ist 100 % klimaneutral dank Kompensation."}],
        },
    )
    assert r_batch.status_code == 200
    item0 = r_batch.json()["items"][0]
    assert item0["ok"] is True
    assert len(item0["findings"]) >= 1
    assert "exports" in item0 and "csv" in item0["exports"]
