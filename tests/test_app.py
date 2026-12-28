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
from app.scanner import ScanValidationError, segment_candidate_claims, validate_public_url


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
        if "klimaneutral" in claim or "climate neutral" in claim or "co2-neutral" in claim:
            risk = ("high_risk", 0.94, {"high_risk": 0.94, "evidence_needed": 0.05, "low_risk": 0.01})
            cat = ("offsetting_neutrality", 0.96)
            miss = 0.93
        elif "siegel" in claim or "badge" in claim:
            risk = ("high_risk", 0.91, {"high_risk": 0.91, "evidence_needed": 0.07, "low_risk": 0.02})
            cat = ("sustainability_label", 0.92)
            miss = 0.95
        elif "nachhaltig" in claim or "umweltfreundlich" in claim or "eco-friendly" in claim:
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


def _make_stripe_mock_transport() -> httpx.MockTransport:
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
                    "metadata": {"plan": "agency"},
                },
            )
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handler)


def _client(tmp_path: Path, dm_status: int = 200, free_text_limit: int = 3) -> tuple[TestClient, Path]:
    db_file = tmp_path / "test.db"
    cfg = Settings(
        dm_api_key="test-key",
        stripe_secret_key="sk_test_dummy",
        db_path=str(db_file),
        free_text_limit=free_text_limit,
        free_url_limit=1,
        base_url="https://greenclaims.app.mintapis.com",
    )
    app = create_app(
        cfg,
        dm_transport=_make_dm_mock_transport(dm_status),
        stripe_transport=_make_stripe_mock_transport(),
    )
    return TestClient(app), db_file


def test_ssr_and_all_seo_pages(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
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
        assert "<title>" in r.text
        assert 'rel="canonical"' in r.text
        assert 'application/ld+json' in r.text
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"

    # Public voice & legal separation check on marketing pages
    home_html = client.get("/").text
    assert "2024/825" in home_html
    assert "keine Rechtsberatung" in home_html
    assert "Green-Claims-Richtlinienvorschlag" in home_html
    assert "DE296812612" in home_html
    assert 'type="password"' not in home_html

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


def test_ssrf_guard_blocks_internal_targets() -> None:
    for bad in [
        "http://127.0.0.1/admin",
        "http://localhost:8000/healthz",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.89.0.1/",
        "file:///etc/passwd",
    ]:
        with pytest.raises(ScanValidationError):
            validate_public_url(bad)


def test_claim_segmentation() -> None:
    text = (
        "Unser Sneaker ist 100 % klimaneutral durch Kompensation. "
        "Lieferzeit beträgt 3 Werktage. "
        "Mit unserem eigenen Öko-Siegel ausgezeichnet."
    )
    spans = segment_candidate_claims(text, max_claims=8)
    assert len(spans) == 2
    assert "klimaneutral" in spans[0].text
    assert "Öko-Siegel" in spans[1].text


def test_scan_end_to_end_and_zero_retention(tmp_path: Path) -> None:
    client, db_file = _client(tmp_path)
    secret_phrase = "SUPERUNIQUE_SNEAKER_98765_TEXT"
    r = client.post(
        "/api/scan",
        json={
            "mode": "text",
            "lang": "de",
            "text": f"{secret_phrase}: Unser Schuh ist 100 % klimaneutral dank Kompensation und trägt unser eigenes Öko-Siegel.",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["counts"]["high_risk"] >= 1
    assert data["engine"]["model"] == "reax-1.5"
    assert data["engine"]["tier"] == "eu"
    assert data["engine"]["tee"] is True
    assert data["engine"]["zero_retention"] is True
    assert "RL (EU) 2024/825" in data["findings"][0]["empco_code"]
    assert ";" in data["exports"]["csv"]
    assert "# ClaimCheck EU" in data["exports"]["markdown"]

    # Verify zero-retention: submitted copy is NOT stored anywhere in SQLite
    raw_db = db_file.read_bytes()
    assert secret_phrase.encode() not in raw_db


def test_scan_upstream_503_honest_error(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, dm_status=503)
    r = client.post(
        "/api/scan",
        json={"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral und umweltfreundlich."},
    )
    assert r.status_code == 503
    assert r.json()["code"] == "upstream_unavailable"


def test_free_rate_limit_enforced(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, free_text_limit=2)
    payload = {"mode": "text", "lang": "de", "text": "Unser Produkt ist 100 % klimaneutral durch Ausgleich."}
    assert client.post("/api/scan", json=payload).status_code == 200
    assert client.post("/api/scan", json=payload).status_code == 200
    r3 = client.post("/api/scan", json=payload)
    assert r3.status_code == 429
    assert "retry-after" in {k.lower() for k in r3.headers.keys()}
    assert r3.json()["code"] == "free_limit_reached"


def test_stripe_checkout_and_workspace_flow(tmp_path: Path) -> None:
    client, db_file = _client(tmp_path)

    # Missing B2B consent -> 400
    r_bad = client.post("/api/checkout", json={"plan": "agency", "lang": "de", "b2b_confirmed": False, "terms_accepted": True})
    assert r_bad.status_code == 400

    # Valid checkout
    r_ok = client.post(
        "/api/checkout",
        headers={"X-Internal-Test": "1"},
        json={"plan": "agency", "lang": "de", "b2b_confirmed": True, "terms_accepted": True},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["checkout_url"].startswith("https://checkout.stripe.com/")

    # Checkout success activates workspace cookie
    r_suc = client.get("/checkout/success?session_id=cs_live_test_123", headers={"X-Internal-Test": "1"}, follow_redirects=False)
    assert r_suc.status_code == 302
    assert r_suc.headers["location"] == "/workspace?welcome=1"
    assert "cc_ws=" in r_suc.headers.get("set-cookie", "")

    # Workspace now accessible with client creation + CSV export
    r_ws = client.get("/workspace")
    assert r_ws.status_code == 200
    assert "AGENCY" in r_ws.text

    r_cl = client.post("/api/workspace/clients", json={"client_name": "AlpenOutdoor GmbH", "domain_hint": "alpenoutdoor.de"})
    assert r_cl.status_code == 201
    folder_id = r_cl.json()["id"]

    r_batch = client.post(
        "/api/workspace/batch-scan",
        json={
            "client_folder_id": folder_id,
            "lang": "de",
            "items": [{"label": "SKU-1", "text": "Unser Rucksack ist 100 % klimaneutral dank Kompensation."}],
        },
    )
    assert r_batch.status_code == 200
    assert len(r_batch.json()["items"]) == 1

    r_csv = client.get("/api/workspace/export.csv")
    assert r_csv.status_code == 200
    assert "SKU-1" in r_csv.text

    # Internal traffic excluded from funnel_events
    conn = sqlite3.connect(db_file)
    cnt = conn.execute("SELECT COUNT(*) FROM funnel_events").fetchone()[0]
    conn.close()
    assert cnt == 0
