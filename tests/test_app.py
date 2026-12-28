from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.scanner import (
    ScanValidationError,
    _build_pinned_request_url,
    csv_safe_cell,
    extract_visible_text_from_html,
    segment_candidate_claims,
    validate_public_url,
)


def _make_dm_mock_transport(status_code: int = 200, delay_s: float = 0.0) -> httpx.MockTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        if delay_s > 0:
            await asyncio.sleep(delay_s)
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
        elif any(w in claim for w in ("nachhaltig", "umweltfreundlich", "eco-friendly", "good for the planet", "climate friendly")):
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
        self.last_acc_id = ""
        self.last_session_id = "cs_live_test_123"

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/v1/checkout/sessions":
                raw = request.content.decode()
                for part in raw.split("&"):
                    if part.startswith("client_reference_id="):
                        self.last_acc_id = part.split("=", 1)[1]
                return httpx.Response(
                    200,
                    json={"id": self.last_session_id, "url": f"https://checkout.stripe.com/c/pay/{self.last_session_id}"},
                )
            if request.method == "GET" and request.url.path == f"/v1/checkout/sessions/{self.last_session_id}":
                return httpx.Response(
                    200,
                    json={
                        "id": self.last_session_id,
                        "mode": "subscription",
                        "payment_status": "paid",
                        "customer": "cus_test_123",
                        "subscription": "sub_test_123",
                        "customer_details": {"email": "buyer@example.com"},
                        "metadata": {"app": "claimcheck-eu", "plan": self.plan, "acceptance_id": self.last_acc_id},
                    },
                )
            if request.method == "GET" and request.url.path == "/v1/checkout/sessions/cs_foreign_other_app":
                return httpx.Response(
                    200,
                    json={
                        "id": "cs_foreign_other_app",
                        "mode": "payment",
                        "payment_status": "paid",
                        "customer": "cus_other",
                        "metadata": {"app": "pdfmint"},
                    },
                )
            if request.method == "GET" and request.url.path == "/v1/checkout/sessions/cs_setup_free":
                return httpx.Response(
                    200,
                    json={
                        "id": "cs_setup_free",
                        "mode": "setup",
                        "payment_status": "no_payment_required",
                        "customer": "cus_other",
                        "metadata": {},
                    },
                )
            if request.method == "GET" and request.url.path == "/v1/subscriptions/sub_test_123":
                price = "price_1Urc1rCozVR51OgaDP97MCB8" if self.plan == "agency" else "price_1Urc1pCozVR51OgavueolbkG"
                return httpx.Response(
                    200,
                    json={"id": "sub_test_123", "status": self.sub_status, "items": {"data": [{"price": {"id": price}}]}},
                )
            if request.method == "GET" and request.url.path == "/v1/customers":
                return httpx.Response(200, json={"data": [{"id": "cus_recover_1", "email": "closedtab@example.com"}]})
            if request.method == "GET" and request.url.path == "/v1/subscriptions":
                price = "price_1Urc1rCozVR51OgaDP97MCB8"
                return httpx.Response(
                    200,
                    json={"data": [{"id": "sub_recover_1", "status": "active", "items": {"data": [{"price": {"id": price}}]}}]},
                )
            if request.method == "GET" and request.url.path == "/v1/subscriptions/sub_recover_1":
                price = "price_1Urc1rCozVR51OgaDP97MCB8"
                return httpx.Response(
                    200,
                    json={"id": "sub_recover_1", "status": "active", "items": {"data": [{"price": {"id": price}}]}},
                )
            if request.method == "POST" and request.url.path == "/v1/billing_portal/sessions":
                return httpx.Response(200, json={"url": "https://billing.stripe.com/p/session/test_portal"})
            return httpx.Response(404, json={"error": "not_found"})

        return httpx.MockTransport(handler)


def _client(
    tmp_path: Path,
    *,
    dm_status: int = 200,
    dm_delay: float = 0.0,
    free_text_limit: int = 3,
    stripe_state: _StripeMockState | None = None,
    sub_recheck_seconds: int = 900,
) -> tuple[TestClient, Path, list[dict[str, Any]], _StripeMockState]:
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
        dm_transport=_make_dm_mock_transport(dm_status, delay_s=dm_delay),
        stripe_transport=st.transport(),
        mail_transport=httpx.MockTransport(mail_handler),
    )
    return TestClient(app), db_file, sent_mails, st


def test_ssr_seo_avv_art28_and_404(tmp_path: Path) -> None:
    client, _, _, _ = _client(tmp_path)
    for route in ["/", "/de/greenwashing-check-webseite", "/de/empco-richtlinie-pruefen", "/eu-green-claims-checker", "/de/klimaneutral-werbung-pruefen", "/impressum", "/datenschutz", "/agb", "/workspace"]:
        assert client.get(route).status_code == 200
        assert client.head(route).status_code == 200

    agb = client.get("/agb").text
    assert "CC-AVV-1.2" in agb
    assert "Art. 28 Abs. 3 lit. e" in agb
    assert "Art. 28 Abs. 3 lit. f" in agb
    assert "Art. 28 Abs. 3 lit. g" in agb
    assert "Art. 28 Abs. 3 lit. h" in agb
    assert "Rückgabe oder Löschung" in agb

    assert client.get("/nonexistent").status_code == 404
    assert "text/html" in client.get("/nonexistent").headers["content-type"]


def test_cr2_runon_overlength_div_and_short_headings(tmp_path: Path) -> None:
    # 1. Run-on 920-char line ending with "- 100 % klimaneutral" must NOT be silently cut at 700 chars!
    runon = ("Hochwertiges Produkt mit robuster Verarbeitung und 2 Jahren Gewährleistung " * 12) + "- 100 % klimaneutral"
    assert len(runon) > 850
    client, _, _, _ = _client(tmp_path)
    r = client.post("/api/scan", json={"mode": "text", "lang": "de", "text": runon})
    assert r.status_code == 200
    data = r.json()
    assert data["counts"]["high_risk"] >= 1
    assert any("klimaneutral" in f["quote"] for f in data["findings"])

    # 2. Over-length (>12,000 chars) returns clean HTTP 400 (not silent truncation!)
    r_over = client.post("/api/scan", json={"mode": "text", "lang": "de", "text": ("A" * 12_100) + " klimaneutral"})
    assert r_over.status_code == 400

    # 3. HTML extraction includes <div>, <span>, short headings ("CO2-neutral"), and >800 char paragraphs
    html = "<html><body><h1>CO2-neutral</h1><div><span>Unser Sneaker ist nachhaltig</span></div><p>" + ("Sachliche Info " * 70) + "klimaneutral.</p></body></html>"
    _, extracted, trunc = extract_visible_text_from_html(html)
    assert not trunc
    assert "CO2-neutral" in extracted
    assert "Unser Sneaker ist nachhaltig" in extracted
    assert "klimaneutral." in extracted

    # 4. German date "seit dem 27. September 2026" is NOT split in half
    spans, total = segment_candidate_claims("Die Richtlinie gilt seit dem 27. September 2026 in der EU. Unser Schuh wiegt 420 g. Er ist blau.")
    assert total == 3
    assert "27. September 2026" in spans[0].text


def test_ma2_umlaut_domain_punycode_host() -> None:
    pinned, host_hdr = _build_pinned_request_url("https://müller.de/produkte", "93.184.216.34", "xn--mller-kva.de")
    assert host_hdr == "xn--mller-kva.de"
    assert host_hdr.isascii()
    assert "93.184.216.34" in pinned
    for bad in ["http://127.0.0.1/", "https://example.com:99999/", "http://a..b/", "file:///etc/passwd"]:
        with pytest.raises(ScanValidationError):
            validate_public_url(bad)


def test_ma1_parallel_rate_limit_cannot_be_bypassed(tmp_path: Path) -> None:
    client, _, _, _ = _client(tmp_path, dm_delay=0.05, free_text_limit=3)

    async def fire_parallel() -> list[int]:
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
            tasks = [
                ac.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral."})
                for _ in range(10)
            ]
            resps = await asyncio.gather(*tasks)
            return [r.status_code for r in resps]

    codes = asyncio.run(fire_parallel())
    assert codes.count(200) == 3
    assert codes.count(429) == 7


def test_cr1_ma3_ma4_stripe_hardening_recovery_folders_and_magic_link(tmp_path: Path) -> None:
    # 1. CR-1: Foreign one-off or free setup Stripe session CANNOT unlock a workspace!
    c1, _, mails1, st1 = _client(tmp_path / "cr1", stripe_state=_StripeMockState(plan="agency"), sub_recheck_seconds=0)
    r_foreign = c1.get("/checkout/success?session_id=cs_foreign_other_app", follow_redirects=False)
    assert r_foreign.status_code == 302 and r_foreign.headers["location"] == "/#pricing"
    assert "cc_ws=" not in r_foreign.headers.get("set-cookie", "")

    r_setup = c1.get("/checkout/success?session_id=cs_setup_free", follow_redirects=False)
    assert r_setup.status_code == 302 and r_setup.headers["location"] == "/#pricing"
    assert "cc_ws=" not in r_setup.headers.get("set-cookie", "")

    # Legitimate checkout -> acceptance recorded -> success unlocks ONCE
    r_co = c1.post("/api/checkout", json={"plan": "agency", "lang": "de", "b2b_confirmed": True, "terms_accepted": True})
    assert r_co.status_code == 200
    r_suc = c1.get("/checkout/success?session_id=cs_live_test_123", follow_redirects=False)
    assert r_suc.status_code == 302 and r_suc.headers["location"] == "/workspace?welcome=1"
    assert "cc_ws=" in r_suc.headers.get("set-cookie", "")

    # Reuse blocked for second browser
    c_other = TestClient(c1.app)
    r_reuse = c_other.get("/checkout/success?session_id=cs_live_test_123", follow_redirects=False)
    assert r_reuse.headers["location"] == "/workspace?login=1"

    # MA-4: Agency folders shown in table & CSV + filterable
    r_f = c1.post("/api/workspace/clients", json={"client_name": "BergShop GmbH", "domain_hint": "bergshop.de"})
    assert r_f.status_code == 201
    fid = r_f.json()["id"]
    r_b = c1.post("/api/workspace/batch-scan", json={"client_folder_id": fid, "items": [{"label": "BS-1", "text": "Unser Rucksack ist 100 % klimaneutral."}]})
    assert r_b.status_code == 200
    assert r_b.json()["items"][0]["folder_name"] == "BergShop GmbH"
    ws_html = c1.get("/workspace").text
    assert "BergShop GmbH" in ws_html and "Kunden-Ordner" in ws_html
    csv_all = c1.get("/api/workspace/export.csv").text
    assert "Kunden-Ordner" in csv_all and "BergShop GmbH" in csv_all
    assert "BS-1" in c1.get(f"/api/workspace/export.csv?folder={fid}").text

    # past_due subscriber can still open Billing Portal (to fix card / cancel), but scans are blocked!
    st1.sub_status = "past_due"
    assert c1.post("/api/workspace/billing-portal").status_code == 200
    assert c1.get("/workspace").status_code == 200 and "past_due" in c1.get("/workspace").text

    # 2. MA-3: Buyer who closed tab before /checkout/success recovers via Stripe email lookup + POST magic link
    c2, _, mails2, _ = _client(tmp_path / "ma3")
    r_ml = c2.post("/api/workspace/magic-link", json={"email": "closedtab@example.com"})
    assert r_ml.status_code == 200 and len(mails2) == 1
    token = mails2[0]["text"].split("token=")[1].split()[0]
    # GET shows confirm page WITHOUT consuming token (safe from email scanners!)
    assert c2.get(f"/workspace/login?token={token}").status_code == 200
    assert c2.get(f"/workspace/login?token={token}").status_code == 200
    # POST consumes token once and logs in
    r_post = c2.post("/workspace/login", data={"token": token}, follow_redirects=False)
    assert r_post.status_code == 302 and "cc_ws=" in r_post.headers.get("set-cookie", "")
    # Second POST fails
    assert c2.post("/workspace/login", data={"token": token}, follow_redirects=False).headers["location"] == "/workspace?expired=1"

    # Magic-link rate limit (4th request -> 429)
    c2.post("/api/workspace/magic-link", json={"email": "closedtab@example.com"})
    c2.post("/api/workspace/magic-link", json={"email": "closedtab@example.com"})
    assert c2.post("/api/workspace/magic-link", json={"email": "closedtab@example.com"}).status_code == 429
    assert csv_safe_cell("=1+1") == "'=1+1"
