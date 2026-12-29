from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import idna
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.scanner import (
    ScanValidationError,
    _build_pinned_request_url,
    _local_context_window,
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
        self.portal_return_url = ""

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
                self.portal_return_url = parse_qs(request.content.decode())["return_url"][0]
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
        base_url="https://claimcheck.decisionmodels.io",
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
    assert st1.portal_return_url == "https://claimcheck.decisionmodels.io/workspace"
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


def test_r4_c1_inline_tags_footer_nav_and_m5_m3_m6() -> None:
    # C-1a: Footer and nav claims are NEVER silently dropped
    html = (
        "<html><body>"
        "<nav>100 % klimaneutraler Versand</nav>"
        "<main>"
        "<p>Unser Versand ist CO<sub>2</sub>-neutral.</p>"
        "<p>Wir sind <strong>nicht</strong> klimaneutral, <a href='/x'>zu</a> 100 % <em>aus</em> Leder.</p>"
        "</main>"
        "<footer>Wir versenden 100 % klimaneutral.</footer>"
        "</body></html>"
    )
    _, extracted, trunc = extract_visible_text_from_html(html)
    assert not trunc
    assert "100 % klimaneutraler Versand" in extracted
    assert "Unser Versand ist CO2-neutral." in extracted
    assert "Wir sind nicht klimaneutral, zu 100 % aus Leder." in extracted
    assert "Wir versenden 100 % klimaneutral." in extracted

    # m-3: Control chars in URL rejected with ScanValidationError (never 500)
    for bad_ctrl in ["https://example.com/\x00foo", "https://example.com/\x7fbar", "https://example.com/\r\nX"]:
        with pytest.raises(ScanValidationError):
            validate_public_url(bad_ctrl)

    # m-5: UTS #46 IDNA preserves sharp-s (fußball.de -> xn--fuball-cta.de, NOT fussball.de)
    assert idna.encode("fußball.de", uts46=True).decode("ascii") == "xn--fuball-cta.de"

    # m-6: Surrounding context window centers on later claims (not always chars 0..2400)
    long_doc = ("Intro text. " * 300) + "Nachweis: Zertifikat XYZ-999 gilt für dieses Produkt. " + ("Tail. " * 100)
    pos = long_doc.index("Zertifikat XYZ-999")
    win = _local_context_window(long_doc, pos, pos + 30, window_chars=600)
    assert "Zertifikat XYZ-999" in win
    assert len(win) <= 600


def test_r4_m1_case_insensitive_returning_buyer_and_webhook(tmp_path: Path) -> None:
    sent_mails: list[dict[str, Any]] = []
    webhook_secret = "whsec_test_r4_secret"

    def mail_handler(request: httpx.Request) -> httpx.Response:
        sent_mails.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={"id": "m1"})

    # Mock Stripe with case-sensitive /v1/customers AND case-insensitive /v1/customers/search
    customers = [
        {"id": "cus_erika", "email": "Erika.Muster@Firma.de"},
        {"id": "cus_returning", "email": "return@firma.de"},
    ]
    subs_by_cust = {
        "cus_erika": [
            {"id": "sub_erika_active", "status": "active", "items": {"data": [{"price": {"id": "price_1Urc1pCozVR51OgavueolbkG"}}]}},
        ],
        "cus_returning": [
            {"id": "sub_old_canceled", "status": "canceled", "items": {"data": [{"price": {"id": "price_1Urc1pCozVR51OgavueolbkG"}}]}},
            {"id": "sub_new_active", "status": "active", "items": {"data": [{"price": {"id": "price_1Urc1rCozVR51OgaDP97MCB8"}}]}},
        ],
    }

    def stripe_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/customers/search":
            q = (request.url.params.get("query") or "").lower()
            found = [c for c in customers if f"email:'{c['email'].lower()}'" in q]
            return httpx.Response(200, json={"data": found})
        if request.url.path == "/v1/customers":
            em = request.url.params.get("email") or ""
            # Strict case-sensitive like real Stripe!
            found = [c for c in customers if c["email"] == em]
            return httpx.Response(200, json={"data": found})
        if request.url.path == "/v1/subscriptions":
            cid = request.url.params.get("customer") or ""
            return httpx.Response(200, json={"data": subs_by_cust.get(cid, [])})
        if request.url.path.startswith("/v1/subscriptions/"):
            sid = request.url.path.rsplit("/", 1)[-1]
            for slist in subs_by_cust.values():
                for s in slist:
                    if s["id"] == sid:
                        return httpx.Response(200, json=s)
        return httpx.Response(404, json={"error": "not_found"})

    cfg = Settings(
        dm_api_key="test-key",
        stripe_secret_key="sk_test_dummy",
        stripe_webhook_secret=webhook_secret,
        resend_api_key="re_test_dummy",
        db_path=str(tmp_path / "m1.db"),
        database_url="",
        base_url="https://claimcheck.decisionmodels.io",
    )
    app = create_app(
        cfg,
        dm_transport=_make_dm_mock_transport(),
        stripe_transport=httpx.MockTransport(stripe_handler),
        mail_transport=httpx.MockTransport(mail_handler),
    )
    client = TestClient(app)

    # 1. Mixed-case customer found even when user types lowercase!
    r1 = client.post("/api/workspace/magic-link", json={"email": "erika.muster@firma.de"})
    assert r1.status_code == 200 and len(sent_mails) == 1

    # 2. Returning customer with old local canceled workspace recovers NEW active subscription!
    app.state.db.upsert_workspace_from_subscription(
        stripe_session_id="cs_old_1",
        plan="shop",
        stripe_customer_id="cus_returning",
        stripe_subscription_id="sub_old_canceled",
        customer_email="return@firma.de",
        subscription_status="canceled",
    )
    r2 = client.post("/api/workspace/magic-link", json={"email": "return@firma.de"})
    assert r2.status_code == 200 and len(sent_mails) == 2
    ws_new = app.state.db.find_workspace_by_email("return@firma.de")
    assert ws_new is not None and ws_new["stripe_subscription_id"] == "sub_new_active" and ws_new["plan"] == "agency"

    # 3. Signed Stripe webhook: customer.subscription.deleted marks ended_at promptly, and invalid sig is rejected
    ev_payload = json.dumps({
        "type": "customer.subscription.deleted",
        "data": {"object": {"id": "sub_erika_active", "status": "canceled", "items": {"data": [{"price": {"id": "price_1Urc1pCozVR51OgavueolbkG"}}]}}},
    }).encode("utf-8")
    assert client.post("/api/webhooks/stripe", content=ev_payload, headers={"stripe-signature": "t=1,v1=bad"}).status_code == 400
    ts = str(int(time.time()))
    sig = hmac.new(webhook_secret.encode(), f"{ts}.".encode() + ev_payload, hashlib.sha256).hexdigest()
    r_wh = client.post("/api/webhooks/stripe", content=ev_payload, headers={"stripe-signature": f"t={ts},v1={sig}"})
    assert r_wh.status_code == 200
    ws_erika = app.state.db.find_workspace_by_subscription("sub_erika_active")
    assert ws_erika["subscription_status"] == "canceled" and ws_erika["ended_at"] != ""

    # 4. m-2: Reactivating an unpaid/canceled workspace CLEARS ended_at so purge_expired_records NEVER deletes it!
    with app.state.db._conn() as conn:
        app.state.db._exec(conn, "UPDATE workspaces SET ended_at = '2025-01-01T00:00:00Z' WHERE id = ?", (ws_erika["id"],))
    app.state.db.update_workspace_subscription(ws_erika["id"], status="active", plan="shop")
    ws_react = app.state.db.get_workspace(ws_erika["id"])
    assert ws_react["ended_at"] == ""
    assert app.state.db.purge_expired_records() == 0
    assert app.state.db.get_workspace(ws_erika["id"]) is not None


def test_r4_m2_unbounded_csv_pagination_m3_truncation_m1_past_due_and_paid_race(tmp_path: Path) -> None:
    st = _StripeMockState(plan="agency", sub_status="active")
    c, _, _, _ = _client(tmp_path / "m2m3", stripe_state=st, sub_recheck_seconds=0)
    c.post("/api/checkout", json={"plan": "agency", "lang": "de", "b2b_confirmed": True, "terms_accepted": True})
    c.get("/checkout/success?session_id=cs_live_test_123", follow_redirects=False)

    ws = c.app.state.db.find_workspace_by_email("buyer@example.com")
    folders = c.app.state.db.list_client_folders(ws["id"])
    fid = folders[0]["id"]

    # Insert 250 review logs -> M-2: CSV exports ALL 250, /workspace paginates cleanly with count!
    for i in range(250):
        c.app.state.db.add_review_log(
            ws["id"],
            fid,
            f"SKU-{i:03d}",
            "text",
            1,
            0,
            2,
            coverage_checked=1,
            coverage_total=1,
            coverage_complete=(i != 249),
            source_truncated=(i == 249),
        )
    html_p1 = c.get("/workspace").text
    assert "Zeige 1–100 von 250 Einträgen" in html_p1
    assert "Teilprüfung (1/1, gekürzt)" in html_p1
    assert "Seite 1/3" in html_p1
    html_p3 = c.get("/workspace?page=3").text
    assert "Zeige 201–250 von 250 Einträgen" in html_p3

    csv_text = c.get("/api/workspace/export.csv").text
    csv_lines = [ln for ln in csv_text.strip().splitlines() if ln.strip()]
    assert len(csv_lines) == 251  # header + 250 rows!
    assert "Vollständigkeit" in csv_lines[0]
    assert "Teilprüfung (1/1, gekürzt)" in csv_text

    # m-1: past_due workspace hides single-check form AND rejects from_workspace /api/scan with 402!
    st.sub_status = "past_due"
    ws_pd_html = c.get("/workspace").text
    assert 'id="ws-single-form"' not in ws_pd_html
    assert "pausiert" in ws_pd_html
    r_pd_scan = c.post(
        "/api/scan",
        json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral.", "client_folder_id": fid, "from_workspace": True},
    )
    assert r_pd_scan.status_code == 402

    # Paid quota concurrency race: 10 parallel requests with only 3 units remaining -> exactly 3 succeed!
    st.sub_status = "active"
    with c.app.state.db._conn() as conn:
        c.app.state.db._exec(conn, "UPDATE workspaces SET used_this_month = 2497 WHERE id = ?", (ws["id"],))
    cookie_val = c.cookies.get("cc_ws")

    async def fire_paid_parallel() -> list[int]:
        transport = httpx.ASGITransport(app=c.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies={"cc_ws": cookie_val}) as ac:
            tasks = [
                ac.post("/api/scan", json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral.", "from_workspace": True})
                for _ in range(10)
            ]
            resps = await asyncio.gather(*tasks)
            return [r.status_code for r in resps]

    paid_codes = asyncio.run(fire_paid_parallel())
    assert paid_codes.count(200) == 3
    assert paid_codes.count(429) == 7
    assert c.app.state.db.get_workspace(ws["id"])["used_this_month"] == 2500


def test_r5_cra_unclosed_head_maa_line_wraps_and_mac_search_exact_email(tmp_path: Path) -> None:
    # CR-A: HTML page omitting optional </head> must NEVER drop <body>!
    unclosed_head = (
        "<!DOCTYPE html><html lang=de><head><meta charset=utf-8><title>Test Shop</title>"
        '<meta name="description" content="Schuhe und Taschen online kaufen">'
        "<body><h1>Unser Sneaker</h1><p>Unser Versand ist 100 % klimaneutral.</p></body></html>"
    )
    _, extracted_uh, trunc_uh = extract_visible_text_from_html(unclosed_head)
    assert not trunc_uh
    assert "Unser Versand ist 100 % klimaneutral." in extracted_uh
    assert "Unser Sneaker" in extracted_uh

    # MA-A: Source line wraps inside HTML text nodes collapse to spaces (never split sentences mid-negation!)
    wrapped_html = (
        "<html><body>"
        "<p>Wir sind <strong>nicht</strong>\nklimaneutral und werben auch nicht\ndamit.</p>"
        "<p>\nDieses Produkt ist nicht\nklimaneutral.\n</p>"
        "<!-- hidden comment klimaneutral -->"
        "</body></html>"
    )
    _, extracted_wr, _ = extract_visible_text_from_html(wrapped_html)
    assert "Wir sind nicht klimaneutral und werben auch nicht damit." in extracted_wr
    assert "Dieses Produkt ist nicht klimaneutral." in extracted_wr
    assert "hidden comment" not in extracted_wr

    # MA-C: Stripe Customer Search substring match (max.mueller@example.org) MUST NOT grant access to mueller@example.org!
    sent_mails: list[dict[str, Any]] = []

    def mail_handler(request: httpx.Request) -> httpx.Response:
        sent_mails.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={"id": "m_mac"})

    def stripe_substring_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/customers/search":
            # Simulates Stripe substring/token match returning max.mueller@example.org for mueller@example.org
            return httpx.Response(200, json={"data": [{"id": "cus_victim", "email": "max.mueller@example.org"}]})
        if request.url.path == "/v1/customers":
            return httpx.Response(200, json={"data": []})
        if request.url.path == "/v1/subscriptions":
            return httpx.Response(
                200,
                json={"data": [{"id": "sub_victim", "status": "active", "items": {"data": [{"price": {"id": "price_1Urc1rCozVR51OgaDP97MCB8"}}]}}]},
            )
        return httpx.Response(404, json={"error": "not_found"})

    cfg = Settings(
        dm_api_key="test-key",
        stripe_secret_key="sk_test_dummy",
        resend_api_key="re_test_dummy",
        db_path=str(tmp_path / "mac.db"),
        database_url="",
        base_url="https://claimcheck.decisionmodels.io",
    )
    app = create_app(
        cfg,
        dm_transport=_make_dm_mock_transport(),
        stripe_transport=httpx.MockTransport(stripe_substring_handler),
        mail_transport=httpx.MockTransport(mail_handler),
    )
    client = TestClient(app)
    r = client.post("/api/workspace/magic-link", json={"email": "mueller@example.org"})
    assert r.status_code == 200
    assert len(sent_mails) == 0
    assert app.state.db.find_workspace_by_email("mueller@example.org") is None


def test_r6_linear_html_parser_adversarial_512kb_performance() -> None:
    """512 KB adversarial unclosed-tag HTML must parse in strictly linear O(N) time (< 0.5s each)."""
    n = 512_000

    def fill(unit: str) -> str:
        return (unit * (n // len(unit) + 1))[:n]

    cases = [
        fill("<div class=x>\n  <p>Unser Sneaker ist toll.\n  Jetzt kaufen.</p>\n</div>\n"),
        fill("<p>Absatz Text\n"),
        "<ul>" + fill("<li>Artikel\n"),
        fill("<font>ab "),
    ]
    for html in cases:
        t0 = time.perf_counter()
        _, text, _ = extract_visible_text_from_html(html)
        dt = time.perf_counter() - t0
        assert dt < 0.5, f"HTML extraction took too long: {dt:.3f}s"
        assert len(text) > 0

    # Self-closing <svg/> and unclosed <svg> (with or without enclosing <div>) must not swallow body (MA-D!)
    edge = "<title>Shop Titel</title><body><svg/><p>Unser Versand ist 100 % klimaneutral.</p></body>"
    title, extracted, _ = extract_visible_text_from_html(edge)
    assert title == "Shop Titel"
    assert "Unser Versand ist 100 % klimaneutral." in extracted

    unclosed_svg = (
        '<!DOCTYPE html><html lang=de><head><title>Test Shop Demo</title>'
        '<meta name="description" content="Schuhe und Taschen online kaufen"></head><body>'
        '<div class="logo"><svg viewBox="0 0 10 10"><path d="M0 0h10"></path></div>'
        '<h1>Unser Sneaker</h1><p>Unser Versand ist 100 % klimaneutral.</p></body></html>'
    )
    _, extracted_svg, _ = extract_visible_text_from_html(unclosed_svg)
    assert "Unser Sneaker" in extracted_svg
    assert "Unser Versand ist 100 % klimaneutral." in extracted_svg

    # m-1: Adversarial <svg> flood + mismatched </style> flood (512 KB) stays strictly O(N) (< 0.5s!)
    hostile = ("<svg>" * 51_200) + ("</style>" * 32_000) + "<p>Unser Produkt ist klimaneutral.</p>"
    t0 = time.perf_counter()
    _, extracted_h, _ = extract_visible_text_from_html(hostile)
    assert (time.perf_counter() - t0) < 0.5
    assert "Unser Produkt ist klimaneutral." in extracted_h


def test_legacy_mintapis_host_301_pages_and_no_redirect_for_api_static_checkout(tmp_path: Path) -> None:
    c, _, _, _ = _client(tmp_path / "host301")
    old_hdr = {"host": "greenclaims.app.mintapis.com"}

    # Public HTML GET/HEAD pages redirect 301 to canonical claimcheck.decisionmodels.io
    r_home = c.get("/de/empco-richtlinie-pruefen?utm=1", headers=old_hdr, follow_redirects=False)
    assert r_home.status_code == 301
    assert r_home.headers["location"] == "https://claimcheck.decisionmodels.io/de/empco-richtlinie-pruefen?utm=1"

    r_head = c.head("/", headers=old_hdr, follow_redirects=False)
    assert r_head.status_code == 301
    assert r_head.headers["location"] == "https://claimcheck.decisionmodels.io/"

    # /healthz, /api/*, /static/*, /checkout/*, /workspace/login MUST answer without redirect on old host!
    assert c.get("/healthz", headers=old_hdr, follow_redirects=False).status_code == 200
    assert c.get("/static/favicon.svg", headers=old_hdr, follow_redirects=False).status_code == 200
    r_co = c.get("/checkout/success", headers=old_hdr, follow_redirects=False)
    assert r_co.status_code == 302 and r_co.headers["location"] == "/#pricing"
    r_api = c.post("/api/scan", headers=old_hdr, json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral."})
    assert r_api.status_code == 200

    # Canonical host serves pages with canonical claimcheck.decisionmodels.io
    r_new = c.get("/", headers={"host": "claimcheck.decisionmodels.io"}, follow_redirects=False)
    assert r_new.status_code == 200
    assert 'href="https://claimcheck.decisionmodels.io/"' in r_new.text


def test_legacy_checkout_keeps_workspace_on_the_cookie_host(tmp_path: Path) -> None:
    client, _, _, stripe = _client(tmp_path)
    old_base = "https://greenclaims.app.mintapis.com"
    old = TestClient(client.app, base_url=old_base)
    anonymous = old.head("/workspace", follow_redirects=False)
    assert anonymous.status_code == 301
    assert anonymous.headers["location"] == "https://claimcheck.decisionmodels.io/workspace"
    assert anonymous.headers["cache-control"] == "no-store"

    checkout = old.post(
        "/api/checkout",
        json={"plan": "agency", "lang": "de", "b2b_confirmed": True, "terms_accepted": True},
    )
    assert checkout.status_code == 200
    workspace = old.get("/checkout/success?session_id=cs_live_test_123")
    assert workspace.status_code == 200
    assert str(workspace.url) == f"{old_base}/workspace?welcome=1"
    assert workspace.headers["cache-control"] == "no-store"
    assert 'id="btn-billing-portal"' in workspace.text

    assert old.post("/api/workspace/billing-portal").status_code == 200
    assert stripe.portal_return_url == f"{old_base}/workspace"

    assert old.post("/api/workspace/logout").status_code == 200
    assert old.get("/workspace", follow_redirects=False).status_code == 301


def test_ses_smtp_takes_precedence_over_resend(tmp_path: Path) -> None:
    ses_sent: list[tuple[str, str, str]] = []
    resend_called = []

    def mail_handler(request: httpx.Request) -> httpx.Response:
        resend_called.append(request.url.path)
        return httpx.Response(200, json={"id": "mail_resend"})

    cfg = Settings(
        dm_api_key="test-key",
        stripe_secret_key="sk_test_dummy",
        resend_api_key="re_test_dummy",
        ses_smtp_user="AKIA_TEST",
        ses_smtp_password="pw",
        db_path=str(tmp_path / "ses.db"),
        database_url="",
        base_url="https://claimcheck.decisionmodels.io",
    )
    app = create_app(
        cfg,
        dm_transport=_make_dm_mock_transport(),
        mail_transport=httpx.MockTransport(mail_handler),
        ses_sender=lambda to, subj, body: ses_sent.append((to, subj, body)),
    )
    app.state.db.upsert_workspace_from_subscription(
        stripe_session_id="cs_ses_1",
        plan="shop",
        stripe_customer_id="cus_ses_1",
        stripe_subscription_id="sub_ses_1",
        customer_email="buyer@firma.de",
        subscription_status="active",
    )
    c = TestClient(app)
    assert c.get("/healthz").json()["mail_configured"] is True
    r = c.post("/api/workspace/magic-link", json={"email": "buyer@firma.de"})
    assert r.status_code == 200
    assert len(ses_sent) == 1 and ses_sent[0][0] == "buyer@firma.de"
    assert len(resend_called) == 0
