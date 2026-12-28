from __future__ import annotations

import asyncio
import csv
import io
import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import Settings
from app.content import EMPCO_CRITERIA

# Environmental / sustainability claim trigger regexes (DE + EN)
CLAIM_TRIGGER_RE = re.compile(
    r"""(?ix)
    \b(
        klimaneutral\w*|co2[- ]?neutral\w*|klimapositiv\w*|treibhausgas\w*|
        kompensier\w*|kompensation\w*|ausgleich\w*|klimaschutzprojekt\w*|
        nachhaltig\w*|umweltfreundlich\w*|umweltbewusst\w*|umweltschonend\w*|
        ökolog\w*|oekolog\w*|öko[- ]?\w*|oeko[- ]?\w*|grün\w*|gruen\w*|
        bio[- ]?(?:baumwolle|qualität|sneaker|material|kunststoff|abfall|zertifiz\w*|abbaubar\w*)?|
        biologisch\s+abbaubar\w*|kompostierbar\w*|plastikfrei\w*|emissionsfrei\w*|
        schadstofffrei\w*|recyc\w*|altpapier|ressourcenschon\w*|
        siegel|gütesiegel|nachhaltigkeitssiegel|zertifiz\w*|ecolabel|blauer\s+engel|fsc|gots|oeko-tex|
        bis\s+20[2-5]\d|net[- ]?zero|
        climate[- ]?neutral\w*|carbon[- ]?neutral\w*|climate[- ]?positive|carbon[- ]?negative|
        carbon\s+offset\w*|offsetting|carbon\s+credit\w*|
        sustainab\w*|eco[- ]?friendly|planet[- ]?friendly|earth[- ]?friendly|environmentally\s+friendly|
        green\s+(?:choice|product|shoe|packaging|shipping|energy|living|washing|standard|label|badge)|
        biodegradable|compostable|plastic[- ]?free|zero[- ]?emission\w*|zero[- ]?waste|
        eco[- ]?(?:badge|seal|label|certified|trust|star)|sustainability\s+(?:label|badge|seal)|
        by\s+20[2-5]\d
    )\b
    """
)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


class ScanValidationError(Exception):
    pass


class UrlFetchError(Exception):
    pass


class UpstreamUnavailableError(Exception):
    def __init__(self, message: str, status_code: int = 503) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ClaimSpan:
    text: str
    start: int
    end: int
    trigger_hit: bool


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT_NET:
        return False
    return True


def validate_public_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url:
        raise ScanValidationError("Bitte eine gültige https://-URL angeben.")
    if "://" in url:
        if not url.lower().startswith(("http://", "https://")):
            raise ScanValidationError("Nur öffentliche http://- oder https://-URLs sind erlaubt.")
    elif re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
        raise ScanValidationError("Nur öffentliche http://- oder https://-URLs sind erlaubt.")
    else:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ScanValidationError("Nur öffentliche http://- oder https://-URLs sind erlaubt.")
    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "metadata.google.internal"} or host.endswith((".local", ".internal", ".localhost")):
        raise ScanValidationError("Interne oder lokale Adressen können nicht gescannt werden.")

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UrlFetchError(f"Domain konnte nicht aufgelöst werden: {host}") from exc

    if not infos:
        raise UrlFetchError(f"Keine IP-Adresse für {host} gefunden.")
    for info in infos:
        ip_str = info[4][0]
        if not _is_public_ip(ip_str):
            raise ScanValidationError("Zieladresse verweist auf ein privates oder geschütztes Netzwerk.")
    return url


async def fetch_url_text(raw_url: str, transport: httpx.AsyncBaseTransport | None = None) -> tuple[str, str, str]:
    """Fetch a public shop/product URL safely with SSRF checks on every redirect hop.

    Returns (final_url, page_title, extracted_text).
    """
    current_url = validate_public_url(raw_url)
    headers = {
        "User-Agent": "ClaimCheckEU-Preflight/1.0 (+https://greenclaims.app.mintapis.com)",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8",
        "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    }

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(8.0, connect=4.0),
        follow_redirects=False,
        transport=transport,
    ) as client:
        resp: httpx.Response | None = None
        for _hop in range(4):
            try:
                resp = await client.get(current_url, headers=headers)
            except httpx.TimeoutException as exc:
                raise UrlFetchError("Zeitüberschreitung beim Abrufen der Zielseite (max. 8 Sekunden).") from exc
            except httpx.HTTPError as exc:
                raise UrlFetchError("Zielseite konnte nicht abgerufen werden.") from exc

            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("location", "")
                if not loc:
                    break
                next_url = urljoin(current_url, loc)
                current_url = validate_public_url(next_url)
                continue
            break

    if resp is None:
        raise UrlFetchError("Keine Antwort von der Zielseite erhalten.")
    if resp.status_code >= 400:
        raise UrlFetchError(f"Zielseite antwortete mit HTTP {resp.status_code}.")

    content_type = resp.headers.get("content-type", "").lower()
    if not any(ct in content_type for ct in ("text/html", "application/xhtml", "text/plain")):
        raise UrlFetchError("Zielseite liefert keinen lesbaren HTML- oder Textinhalt.")

    raw_bytes = resp.content[:512_000]
    html = raw_bytes.decode(resp.encoding or "utf-8", errors="replace")

    if "text/plain" in content_type:
        cleaned = re.sub(r"\s+", " ", html).strip()[:12_000]
        return current_url, urlparse(current_url).hostname or current_url, cleaned

    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    meta_desc = ""
    md = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if md and md.get("content"):
        meta_desc = str(md["content"]).strip()

    for tag in soup(["script", "style", "noscript", "svg", "iframe", "template"]):
        tag.decompose()

    blocks: list[str] = []
    if title:
        blocks.append(title)
    if meta_desc:
        blocks.append(meta_desc)

    seen: set[str] = set()
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "figcaption", "blockquote", "span", "strong"]):
        # Skip tiny UI fragments or deeply nested parent containers duplicated by children
        if el.name == "span" and el.find(["p", "li", "h1", "h2", "h3"]):
            continue
        txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
        if len(txt) < 12 or len(txt) > 800:
            continue
        norm = txt.lower()
        if norm in seen:
            continue
        seen.add(norm)
        blocks.append(txt)
        if sum(len(b) for b in blocks) > 11_000:
            break

    extracted = "\n".join(blocks).strip()[:12_000]
    if len(extracted) < 20:
        raise UrlFetchError("Auf der Zielseite wurde kein auswertbarer Produkt- oder Werbetext gefunden (z. B. reine JS-App oder Login-Schranke).")
    return current_url, title or (urlparse(current_url).hostname or ""), extracted


def segment_candidate_claims(text: str, max_claims: int = 8) -> list[ClaimSpan]:
    """Split text into sentences preserving character spans and select environmental claim candidates."""
    cleaned = text.strip()
    if not cleaned:
        return []

    spans: list[ClaimSpan] = []
    cursor = 0
    for piece in SENTENCE_SPLIT_RE.split(cleaned):
        seg = piece.strip()
        if not seg:
            continue
        pos = cleaned.find(seg, cursor)
        if pos == -1:
            pos = cursor
        cursor = pos + len(seg)
        if len(seg) < 8:
            continue
        hit = bool(CLAIM_TRIGGER_RE.search(seg))
        spans.append(ClaimSpan(text=seg[:700], start=pos, end=pos + len(seg), trigger_hit=hit))

    triggered = [s for s in spans if s.trigger_hit]
    if triggered:
        # Deduplicate near-identical claims while preserving order
        unique: list[ClaimSpan] = []
        seen_norm: set[str] = set()
        for sp in triggered:
            k = re.sub(r"\s+", " ", sp.text.lower()).strip()
            if k in seen_norm:
                continue
            seen_norm.add(k)
            unique.append(sp)
            if len(unique) >= max_claims:
                break
        return unique

    # No explicit environmental keywords found -> send ONE holistic span so reax-1.5 still verifies no implicit claim
    holistic = cleaned[:1200]
    return [ClaimSpan(text=holistic, start=0, end=len(holistic), trigger_hit=False)]


def build_reax_payload(claim_text: str, surrounding_context: str, model: str) -> dict[str, Any]:
    """Build a 3-question Decision Models /v1/systemone payload for reax-1.5 EU-TEE."""
    return {
        "model": model,
        "state": {
            "claim_sentence": claim_text[:900],
            "surrounding_copy": surrounding_context[:2400],
            "framework": "EU Directive (EU) 2024/825 (EmpCo) amending UCPD 2005/29/EC — NOT the separate Green Claims proposal",
        },
        "questions": {
            "risk_level": {
                "type": "choice",
                "instructions": (
                    "Classify the EU Directive (EU) 2024/825 (EmpCo) greenwashing risk of claim_sentence in context. "
                    "Choose high_risk for blacklisted or high-risk claims (offset-based climate/CO2 neutrality, "
                    "self-created/uncertified sustainability badges, vague generic eco/green/sustainable claims without "
                    "prominent concrete qualification, or unverified future net-zero pledges). "
                    "Choose evidence_needed for specific environmental claims that require product-specific substantiation "
                    "or clearer scope limitation. "
                    "Choose low_risk for purely factual, non-environmental, or already narrowly scoped & certified statements."
                ),
                "criteria": {
                    "high_risk": "High EmpCo risk: offset-based neutrality claim, uncertified/in-house eco seal, vague generic green claim without concrete qualification, or future climate target without verified public plan.",
                    "evidence_needed": "Medium EmpCo risk: specific environmental or partial-product claim needing explicit proof, licence ID, or scope qualification.",
                    "low_risk": "Low EmpCo risk: non-environmental copy or narrow, concrete, scoped statement with clear certification/factual basis.",
                },
            },
            "empco_category": {
                "type": "choice",
                "instructions": "Identify the primary EU Directive (EU) 2024/825 (EmpCo) category that best applies to claim_sentence.",
                "criteria": {
                    "offsetting_neutrality": "Annex I No. 4c: Climate/CO2/carbon neutral, reduced, or positive impact claim based on emissions offsetting or compensation.",
                    "generic_claim": "Annex I No. 4a: Generic environmental claim (eco-friendly, green, sustainable, umweltfreundlich, nachhaltig, öko) without recognised excellent environmental performance or immediate specification.",
                    "sustainability_label": "Annex I No. 2a: Sustainability label, eco-seal, or badge not based on a third-party certification scheme or public authority.",
                    "future_commitment": "Art. 6(2)(d) UCPD: Future environmental performance target (e.g. net-zero or emission-free by 2030) without public verifiable implementation plan and independent monitoring.",
                    "partial_or_legal_requirement": "Annex I No. 4b / 10a: Claim about whole product when true only for a component/packaging, or advertising a statutory legal requirement as distinctive.",
                    "other_or_factual": "Purely factual, non-environmental, or already narrowly scoped product description outside EmpCo Annex I prohibitions.",
                },
            },
            "missing_evidence": {
                "type": "noul",
                "instructions": (
                    "Is concrete, verifiable substantiation (e.g. valid third-party licence number, recognised Type I ecolabel, "
                    "explicit component scope, or linked public implementation plan) missing from the surrounding_copy for this claim?"
                ),
                "criteria": {
                    "true": "Verifiable substantiation, certification basis, or clear scope qualification is missing or insufficient in the provided copy.",
                    "false": "No environmental claim is made, or concrete scope and third-party certification/factual details are clearly stated in the copy.",
                },
            },
        },
    }


async def score_claim_reax(
    client: httpx.AsyncClient,
    settings: Settings,
    claim: ClaimSpan,
    full_context: str,
) -> dict[str, Any]:
    """Call POST /v1/systemone with model=reax-1.5 and S1-Region=eu. Never fabricates mock results."""
    if not settings.dm_api_key:
        raise UpstreamUnavailableError(
            "EU-TEE API-Schlüssel ist noch nicht konfiguriert. Bitte später erneut versuchen.",
            status_code=503,
        )

    payload = build_reax_payload(claim.text, full_context, settings.dm_model)
    url = f"{settings.dm_api_base}/v1/systemone"
    headers = {
        "Authorization": f"Bearer {settings.dm_api_key}",
        "S1-Region": settings.dm_region,
        "Content-Type": "application/json",
    }

    last_err: Exception | None = None
    for attempt in range(2):
        t0 = time.perf_counter()
        try:
            resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            last_err = exc
            if attempt == 0:
                await asyncio.sleep(1.0)
                continue
            raise UpstreamUnavailableError(
                "EU-TEE-Auswertung (reax-1.5) hat das Zeitlimit überschritten. Bitte kurz erneut versuchen.",
                status_code=503,
            ) from exc
        except httpx.HTTPError as exc:
            last_err = exc
            if attempt == 0:
                await asyncio.sleep(1.0)
                continue
            raise UpstreamUnavailableError(
                "Verbindung zur EU-TEE-API (reax-1.5) kurzzeitig gestört. Bitte erneut versuchen.",
                status_code=503,
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000)

        if resp.status_code == 503:
            if attempt == 0:
                await asyncio.sleep(1.5)
                continue
            raise UpstreamUnavailableError(
                "Die EU-TEE-Kapazität (reax-1.5) ist kurzzeitig ausgelastet (HTTP 503). Bitte in wenigen Sekunden erneut versuchen.",
                status_code=503,
            )
        if resp.status_code == 429:
            raise UpstreamUnavailableError(
                "Kurzzeitiges Anfragelimit der EU-TEE-API erreicht (HTTP 429). Bitte einen Moment warten.",
                status_code=503,
            )
        if resp.status_code >= 400:
            raise UpstreamUnavailableError(
                f"EU-TEE-API meldete HTTP {resp.status_code}. Die Vorprüfung konnte nicht abgeschlossen werden.",
                status_code=503,
            )

        data = resp.json()
        answers = data.get("answers") or {}
        risk_ans = answers.get("risk_level") or {}
        cat_ans = answers.get("empco_category") or {}
        ev_ans = answers.get("missing_evidence") or {}

        risk_probs = risk_ans.get("probabilities") or {}
        risk_choice = str(risk_ans.get("choice") or "evidence_needed")
        risk_conf = float(risk_ans.get("confidence") or risk_probs.get(risk_choice, 0.5))

        cat_choice = str(cat_ans.get("choice") or "other_or_factual")
        if cat_choice not in EMPCO_CRITERIA:
            cat_choice = "other_or_factual"
        cat_conf = float(cat_ans.get("confidence") or 0.5)

        missing_ev_prob = float(ev_ans.get("noul") if ev_ans.get("noul") is not None else 0.5)

        # Conservative calibration guard: if model says low_risk on non-triggered holistic text, keep low_risk
        if not claim.trigger_hit and risk_choice == "low_risk":
            cat_choice = "other_or_factual"

        return {
            "quote": claim.text,
            "start": claim.start,
            "end": claim.end,
            "trigger_hit": claim.trigger_hit,
            "risk_level": risk_choice,
            "risk_probability": round(risk_conf, 3),
            "risk_probabilities": {k: round(float(v), 3) for k, v in risk_probs.items()},
            "empco_category": cat_choice,
            "category_confidence": round(cat_conf, 3),
            "missing_evidence_probability": round(missing_ev_prob, 3),
            "request_id": resp.headers.get("S1-Request-Id") or data.get("id") or "",
            "model": data.get("model") or settings.dm_model,
            "model_version": data.get("model_version") or "",
            "tier": data.get("tier") or settings.dm_region,
            "input_tokens": int((data.get("usage") or {}).get("input_tokens") or 0),
            "latency_ms": latency_ms,
        }

    raise UpstreamUnavailableError(f"EU-TEE-Auswertung fehlgeschlagen: {last_err}", status_code=503)


def _enrich_finding(raw: dict[str, Any], lang: str, idx: int) -> dict[str, Any]:
    cat = EMPCO_CRITERIA.get(raw["empco_category"], EMPCO_CRITERIA["other_or_factual"])
    is_en = lang == "en"
    risk_level = raw["risk_level"]

    labels = {
        "high_risk": ("High Risk" if is_en else "Hochrisiko"),
        "evidence_needed": ("Evidence Missing" if is_en else "Beleg fehlt"),
        "low_risk": ("Low Risk" if is_en else "Unkritisch"),
    }
    return {
        "index": idx,
        "quote": raw["quote"],
        "start": raw["start"],
        "end": raw["end"],
        "risk_level": risk_level,
        "risk_label": labels.get(risk_level, risk_level),
        "risk_probability": raw["risk_probability"],
        "risk_probability_pct": round(raw["risk_probability"] * 100),
        "risk_probabilities": raw["risk_probabilities"],
        "empco_category": raw["empco_category"],
        "empco_code": cat["code_en"] if is_en else cat["code"],
        "empco_title": cat["title_en"] if is_en else cat["title_de"],
        "missing_evidence_probability": raw["missing_evidence_probability"],
        "missing_evidence_pct": round(raw["missing_evidence_probability"] * 100),
        "required_proof": cat["proof_en"] if is_en else cat["proof_de"],
        "checklist": cat["checklist_en"] if is_en else cat["checklist_de"],
        "request_id": raw["request_id"],
        "latency_ms": raw["latency_ms"],
    }


def build_exports(report: dict[str, Any], lang: str) -> tuple[str, str]:
    """Create CSV and Markdown checklists ready for marketing & legal review handoff."""
    is_en = lang == "en"
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        [
            "No",
            "Risk Level" if is_en else "Ampel",
            "Confidence %" if is_en else "Wahrscheinlichkeit %",
            "EmpCo Reference" if is_en else "EmpCo-Kriterium",
            "Claim Quote" if is_en else "Fundstelle im Text",
            "Missing Evidence %" if is_en else "Beleg-fehlt-Wahrscheinlichkeit %",
            "Required Substantiation" if is_en else "Erforderlicher Beleg-Typ",
            "Next Step Checklist" if is_en else "Prüf- & Formulierungshinweis",
            "Legal Review Status" if is_en else "Status Rechtsfreigabe",
        ]
    )
    for f in report["findings"]:
        writer.writerow(
            [
                f["index"],
                f["risk_label"],
                f["risk_probability_pct"],
                f["empco_code"],
                f["quote"],
                f["missing_evidence_pct"],
                f["required_proof"],
                " | ".join(f["checklist"]),
                "OPEN",
            ]
        )
    csv_text = buf.getvalue()

    lines = [
        f"# ClaimCheck EU — {'EU Directive 2024/825 (EmpCo) Preflight Checklist' if is_en else 'EU-EmpCo (2024/825) Vorprüf-Protokoll'}",
        "",
        f"- **{'Summary' if is_en else 'Zusammenfassung'}:** {report['counts']['high_risk']} {'High Risk' if is_en else 'Hochrisiko'} · {report['counts']['evidence_needed']} {'Evidence Missing' if is_en else 'Beleg fehlt'} · {report['counts']['low_risk']} {'Low Risk' if is_en else 'Unkritisch'}",
        f"- **{'Model / Processing' if is_en else 'Modell / Verarbeitung'}:** `{report['engine']['model']}` ({report['engine']['tier'].upper()}-TEE, Zero-Retention)",
        f"- **{'Disclaimer' if is_en else 'Hinweis'}:** {'Preflight workflow output only — not legal advice. Final approval rests with human reviewers / counsel.' if is_en else 'Technische Vorprüfung — keine Rechtsberatung. Finale Freigabe erfolgt durch Mensch bzw. Rechtsberatung.'}",
        "",
    ]
    for f in report["findings"]:
        lines.append(f"## {f['index']}. [{f['risk_label']} · {f['risk_probability_pct']}%] {f['empco_code']}")
        lines.append(f"> {f['quote']}")
        lines.append("")
        lines.append(f"- **{'Required Proof' if is_en else 'Fehlender Beleg-Typ'}:** {f['required_proof']}")
        for step in f["checklist"]:
            lines.append(f"- [ ] {step}")
        lines.append("")

    return csv_text, "\n".join(lines)


async def run_empco_scan(
    *,
    settings: Settings,
    mode: str,
    text: str | None = None,
    url: str | None = None,
    lang: str = "de",
    max_claims: int = 8,
    dm_transport: httpx.AsyncBaseTransport | None = None,
    fetch_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute end-to-end EU-EmpCo preflight scan against live reax-1.5 EU-TEE."""
    t_start = time.perf_counter()
    source_meta: dict[str, str] = {"mode": mode}

    if mode == "url":
        if not url:
            raise ScanValidationError("Bitte eine Shop- oder Produkt-URL eingeben.")
        final_url, page_title, analyzed_text = await fetch_url_text(url, transport=fetch_transport)
        source_meta["url"] = final_url
        source_meta["title"] = page_title
    elif mode == "text":
        analyzed_text = (text or "").strip()
        if len(analyzed_text) < 12:
            raise ScanValidationError(
                "Please enter at least 12 characters of product or ad copy."
                if lang == "en"
                else "Bitte mindestens 12 Zeichen Produkt- oder Werbetext eingeben."
            )
        if len(analyzed_text) > settings.max_text_chars:
            analyzed_text = analyzed_text[: settings.max_text_chars]
    else:
        raise ScanValidationError("Ungültiger Scan-Modus (erlaubt: text oder url).")

    candidates = segment_candidate_claims(analyzed_text, max_claims=max_claims)
    sem = asyncio.Semaphore(max(1, min(settings.dm_max_concurrency, 3)))

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.dm_timeout_seconds, connect=10.0),
        transport=dm_transport,
    ) as client:

        async def _eval(sp: ClaimSpan) -> dict[str, Any]:
            async with sem:
                return await score_claim_reax(client, settings, sp, analyzed_text)

        raw_results = await asyncio.gather(*[_eval(c) for c in candidates])

    findings = [_enrich_finding(r, lang, i + 1) for i, r in enumerate(raw_results)]
    # Sort findings by severity (high_risk -> evidence_needed -> low_risk), then probability desc
    sev_order = {"high_risk": 0, "evidence_needed": 1, "low_risk": 2}
    findings.sort(key=lambda x: (sev_order.get(x["risk_level"], 3), -x["risk_probability"]))
    for i, f in enumerate(findings, start=1):
        f["index"] = i

    counts = {
        "high_risk": sum(1 for f in findings if f["risk_level"] == "high_risk"),
        "evidence_needed": sum(1 for f in findings if f["risk_level"] == "evidence_needed"),
        "low_risk": sum(1 for f in findings if f["risk_level"] == "low_risk"),
        "total": len(findings),
    }

    if counts["high_risk"] > 0:
        overall_level = "high_risk"
        overall_label = "High Risk — Review Required" if lang == "en" else "Hochrisiko — vor Veröffentlichung prüfen"
    elif counts["evidence_needed"] > 0:
        overall_level = "evidence_needed"
        overall_label = "Substantiation Needed" if lang == "en" else "Belege / Eingrenzung erforderlich"
    else:
        overall_level = "low_risk"
        overall_label = "No Critical EmpCo Flags Detected" if lang == "en" else "Keine kritischen EmpCo-Signale erkannt"

    total_ms = round((time.perf_counter() - t_start) * 1000)
    first_raw = raw_results[0] if raw_results else {}

    report: dict[str, Any] = {
        "source": source_meta,
        "analyzed_text_preview": analyzed_text[:4000],
        "overall": {
            "level": overall_level,
            "label": overall_label,
        },
        "counts": counts,
        "findings": findings,
        "engine": {
            "model": first_raw.get("model") or settings.dm_model,
            "model_version": first_raw.get("model_version") or "",
            "tier": first_raw.get("tier") or settings.dm_region,
            "tee": True,
            "zero_retention": True,
            "request_ids": [r["request_id"] for r in raw_results if r.get("request_id")],
            "total_input_tokens": sum(int(r.get("input_tokens") or 0) for r in raw_results),
            "total_latency_ms": total_ms,
        },
        "legal_notice": (
            "Preflight workflow output based on EU Directive (EU) 2024/825 (EmpCo), distinct from the separate Green Claims proposal. Not legal advice — human/legal sign-off required."
            if lang == "en"
            else "Technische Vorprüfung anhand der geltenden EU-EmpCo-Richtlinie (EU) 2024/825 (getrennt vom separaten Green-Claims-Richtlinienvorschlag). Keine Rechtsberatung — finale Freigabe durch Mensch bzw. Rechtsberatung erforderlich."
        ),
    }
    csv_export, md_export = build_exports(report, lang)
    report["exports"] = {
        "csv": csv_export,
        "markdown": md_export,
    }
    return report
