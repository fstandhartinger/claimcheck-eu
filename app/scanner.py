from __future__ import annotations

import asyncio
import csv
import io
import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
import idna

from app.config import Settings
from app.content import EMPCO_CRITERIA

# Used ONLY to prioritize likely environmental claims first — NEVER to skip sentences
CLAIM_PRIORITY_RE = re.compile(
    r"""(?ix)
    \b(
        klimaneutral\w*|klima[- ]?neutral\w*|klimafreundlich\w*|klimaschonend\w*|klimabewusst\w*|klimapositiv\w*|
        co[2₂][- ]?(?:neutral\w*|frei\w*|arm\w*|reduziert\w*|kompens\w*)|treibhausgas\w*|
        kompensier\w*|kompensation\w*|ausgleich\w*|klimaschutzprojekt\w*|
        nachhaltig\w*|umwelt\w*|ökolog\w*|oekolog\w*|öko[- ]?\w*|oeko[- ]?\w*|grün\w*|gruen\w*|
        planet\w*|energieeffizien\w*|ressourceneffizien\w*|ressourcenschon\w*|
        bio[- ]?(?:baumwolle|qualität|sneaker|material|kunststoff|abfall|zertifiz\w*|abbaubar\w*)?|
        biologisch\s+abbaubar\w*|kompostierbar\w*|plastikfrei\w*|emissionsfrei\w*|
        schadstofffrei\w*|recyc\w*|altpapier|
        siegel|gütesiegel|nachhaltigkeitssiegel|zertifiz\w*|ecolabel|blauer\s+engel|fsc|gots|oeko-tex|
        bis\s+20[2-5]\d|net[- ]?zero|
        climate[- ]?(?:neutral\w*|friendly|positive)|carbon[- ]?(?:neutral\w*|negative|free|offset\w*|credit\w*)|
        offsetting|sustainab\w*|eco[- ]?\w*|planet[- ]?friendly|earth[- ]?friendly|environment\w*|
        green\b|biodegradable|compostable|plastic[- ]?free|zero[- ]?emission\w*|zero[- ]?waste|
        sustainability\s+(?:label|badge|seal)|by\s+20[2-5]\d
    )\b
    """
)

# Abbreviation-safe sentence splitter (German & English)
ABBREV_PAT = re.compile(
    r"(?:\b(?:Nr|Art|Abs|lit|bzw|ca|inkl|zzgl|MwSt|USt|Mio|Mrd|Dr|Prof|Co|St|vgl|ggf|max|min|vs)\.$|\b(?:z|u|d|i|e|B|a|h|S|v)\.$)",
    re.IGNORECASE,
)
GERMAN_DATE_FOLLOW_RE = re.compile(
    r"^\s*(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\b"
)

CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
MAX_FETCH_BYTES = 512_000
MAX_CHUNK_CHARS = 650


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


def _msg(lang: str, de: str, en: str) -> str:
    return en if lang == "en" else de


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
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


def validate_public_url(raw_url: str, lang: str = "de") -> tuple[str, str, str]:
    """Validate URL syntax + DNS resolution to public IPs only.

    Returns (normalized_url, validated_ip, ascii_punycode_host). Never raises ValueError/UnicodeError.
    """
    url = (raw_url or "").strip()
    if not url:
        raise ScanValidationError(_msg(lang, "Bitte eine gültige https://-URL angeben.", "Please enter a valid https:// URL."))
    if any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise ScanValidationError(_msg(lang, "Die URL enthält unzulässige Steuerzeichen.", "URL contains invalid control characters."))
    if "://" in url:
        if not url.lower().startswith(("http://", "https://")):
            raise ScanValidationError(_msg(lang, "Nur öffentliche http://- oder https://-URLs sind erlaubt.", "Only public http:// or https:// URLs are allowed."))
    elif re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
        raise ScanValidationError(_msg(lang, "Nur öffentliche http://- oder https://-URLs sind erlaubt.", "Only public http:// or https:// URLs are allowed."))
    else:
        url = "https://" + url

    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as exc:
        raise ScanValidationError(_msg(lang, "Ungültiges URL-Format oder ungültiger Port.", "Invalid URL format or port.")) from exc

    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ScanValidationError(_msg(lang, "Nur öffentliche http://- oder https://-URLs sind erlaubt.", "Only public http:// or https:// URLs are allowed."))
    if port is not None and not (1 <= port <= 65535):
        raise ScanValidationError(_msg(lang, "Ungültiger Port in der URL.", "Invalid port in URL."))

    host = parsed.hostname.lower().strip(".")
    if not host or ".." in host or host in {"localhost", "metadata.google.internal"} or host.endswith((".local", ".internal", ".localhost")):
        raise ScanValidationError(_msg(lang, "Interne, lokale oder ungültige Adressen können nicht gescannt werden.", "Internal, local, or malformed addresses cannot be scanned."))

    try:
        ipaddress.ip_address(host)
        ascii_host = host
    except ValueError:
        try:
            ascii_host = idna.encode(host, uts46=True).decode("ascii")
        except (idna.IDNAError, UnicodeError) as exc:
            raise ScanValidationError(_msg(lang, "Ungültiger Domainname.", "Invalid domain name.")) from exc

    try:
        infos = socket.getaddrinfo(ascii_host, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise UrlFetchError(_msg(lang, f"Domain konnte nicht aufgelöst werden: {host}", f"Domain could not be resolved: {host}")) from exc

    if not infos:
        raise UrlFetchError(_msg(lang, f"Keine IP-Adresse für {host} gefunden.", f"No IP address found for {host}."))

    validated_ip = ""
    for info in infos:
        ip_str = info[4][0]
        if not _is_public_ip(ip_str):
            raise ScanValidationError(
                _msg(
                    lang,
                    "Zieladresse verweist auf ein privates oder geschütztes Netzwerk.",
                    "Target address resolves to a private or restricted network.",
                )
            )
        if not validated_ip:
            validated_ip = ip_str

    return url, validated_ip, ascii_host


def _build_pinned_request_url(url: str, validated_ip: str, ascii_host: str) -> tuple[str, str]:
    """Rewrite URL host to the validated IP (anti-DNS-rebinding) with ASCII punycode Host header (fixes MA-2!)."""
    parsed = urlparse(url)
    host_header = f"{ascii_host}:{parsed.port}" if parsed.port else ascii_host
    ip_host = f"[{validated_ip}]" if ":" in validated_ip else validated_ip
    netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
    # Encode non-ASCII path safely so httpx never fails with UnicodeEncodeError
    path = parsed.path or "/"
    pinned = urlunparse((parsed.scheme, netloc, path, parsed.params, parsed.query, ""))
    return pinned, host_header


BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "caption", "dd", "details",
        "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer",
        "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr",
        "li", "main", "nav", "ol", "option", "p", "pre", "section", "summary",
        "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)
SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "iframe", "template"})
SVG_BREAKOUT_TAGS = BLOCK_TAGS | {"b", "body", "br", "em", "head", "html", "i", "img", "small", "span", "strong", "sub", "sup", "u"}
_WS_RE = re.compile(r"\s+")
_HWS_RE = re.compile(r"[ \t\r\f\v]+")


class _LinearVisibleTextParser(HTMLParser):
    """Strictly amortized O(N), zero-recursion HTML visible-text extractor.

    Immune to deeply nested/unclosed HTML5 tags (<head>, <p>, <li>, <font>, <svg>), preserves inline markup
    (CO<sub>2</sub>-neutral, <strong>nicht</strong> klimaneutral), keeps <nav> and <footer> claims,
    and collapses source line-wraps outside <pre>.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.meta_desc: str = ""
        self.chunks: list[str] = []
        self.skip_stack: list[str] = []
        self.skip_counts: dict[str, int] = {}
        self.in_title: bool = False
        self.pre_depth: int = 0

    def _break_out_of_svg(self, tag: str) -> None:
        if tag in SVG_BREAKOUT_TAGS:
            while self.skip_stack and self.skip_stack[-1] == "svg":
                self.skip_stack.pop()
                self.skip_counts["svg"] = max(0, self.skip_counts.get("svg", 1) - 1)

    def _capture_meta(self, attrs: list[tuple[str, str | None]]) -> None:
        if self.meta_desc:
            return
        name = ""
        content = ""
        for k, v in attrs:
            lk = (k or "").lower()
            if lk == "name":
                name = (v or "").strip().lower()
            elif lk == "content":
                content = (v or "").strip()
        if name == "description" and content:
            self.meta_desc = content

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "meta":
            self._capture_meta(attrs)
            return
        self._break_out_of_svg(t)
        if t in SKIP_TAGS:
            self.skip_stack.append(t)
            self.skip_counts[t] = self.skip_counts.get(t, 0) + 1
            return
        if self.skip_stack:
            return
        if t == "title":
            self.in_title = True
            return
        if self.in_title and (t == "body" or t in BLOCK_TAGS):
            self.in_title = False
        if t == "br":
            self.chunks.append("\n")
        elif t in BLOCK_TAGS:
            self.chunks.append("\n")
            if t == "pre":
                self.pre_depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "meta":
            self._capture_meta(attrs)
            return
        self._break_out_of_svg(t)
        if self.skip_stack:
            return
        if t == "br" or t in BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        self._break_out_of_svg(t)
        if t in SKIP_TAGS:
            # O(1) guard + amortized O(1) pop guarantees strict O(N) total time even on mismatched </style> floods
            if self.skip_counts.get(t, 0) <= 0:
                return
            while self.skip_stack:
                popped = self.skip_stack.pop()
                self.skip_counts[popped] = max(0, self.skip_counts.get(popped, 1) - 1)
                if popped == t:
                    break
            return
        if self.skip_stack:
            return
        if t == "title":
            self.in_title = False
            return
        if t in BLOCK_TAGS:
            self.chunks.append("\n")
            if t == "pre" and self.pre_depth > 0:
                self.pre_depth -= 1

    def handle_data(self, data: str) -> None:
        if not data or self.skip_stack:
            return
        if self.in_title:
            self.title_parts.append(data)
            return
        if self.pre_depth > 0:
            self.chunks.append(data)
        else:
            self.chunks.append(_WS_RE.sub(" ", data))


def extract_visible_text_from_html(html: str, max_chars: int = 12_000) -> tuple[str, str, bool]:
    """Extract ALL visible text from HTML in O(N) time without DOM recursion.

    Returns (title, extracted_text, was_truncated).
    """
    parser = _LinearVisibleTextParser()
    parser.feed(html)
    parser.close()

    title = _WS_RE.sub(" ", "".join(parser.title_parts)).strip()
    meta_desc = _WS_RE.sub(" ", parser.meta_desc).strip()
    raw_text = "".join(parser.chunks)

    lines: list[str] = []
    seen: set[str] = set()

    def _add(line: str) -> None:
        cleaned = _HWS_RE.sub(" ", line).strip()
        if not cleaned or not any(ch.isalnum() for ch in cleaned):
            return
        norm = cleaned.lower()
        if norm in seen:
            return
        seen.add(norm)
        lines.append(cleaned)

    if title:
        _add(title)
    if meta_desc:
        _add(meta_desc)
    for raw_line in raw_text.splitlines():
        _add(raw_line)

    full = "\n".join(lines).strip()
    was_truncated = len(full) > max_chars
    return title, full[:max_chars], was_truncated


async def fetch_url_text(
    raw_url: str,
    *,
    lang: str = "de",
    max_chars: int = 12_000,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str, str, bool]:
    """Fetch a public shop/product URL safely with anti-DNS-rebinding IP pinning, streaming cap & total deadline.

    Returns (final_url, page_title, extracted_text, was_truncated).
    """
    current_url, validated_ip, ascii_host = validate_public_url(raw_url, lang=lang)
    base_headers = {
        "User-Agent": "ClaimCheckEU-Preflight/1.0 (+https://greenclaims.app.mintapis.com)",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,de;q=0.8" if lang == "en" else "de-DE,de;q=0.9,en;q=0.8",
    }

    status_code = 0
    content_type = ""
    encoding = "utf-8"
    raw_chunks: list[bytes] = []
    bytes_truncated = False

    try:
        async with asyncio.timeout(10.0):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(8.0, connect=4.0),
                follow_redirects=False,
                transport=transport,
            ) as client:
                for _hop in range(4):
                    req_url = current_url
                    headers = dict(base_headers)
                    extensions: dict[str, Any] = {}
                    if transport is None:
                        req_url, host_hdr = _build_pinned_request_url(current_url, validated_ip, ascii_host)
                        headers["Host"] = host_hdr
                        if current_url.lower().startswith("https://"):
                            extensions["sni_hostname"] = ascii_host

                    async with client.stream("GET", req_url, headers=headers, extensions=extensions) as resp:
                        status_code = resp.status_code
                        if status_code in {301, 302, 303, 307, 308}:
                            loc = resp.headers.get("location", "")
                            if not loc:
                                break
                            next_url = urljoin(current_url, loc)
                            current_url, validated_ip, ascii_host = validate_public_url(next_url, lang=lang)
                            continue

                        content_type = resp.headers.get("content-type", "").lower()
                        encoding = resp.encoding or "utf-8"
                        if status_code >= 400:
                            raise UrlFetchError(
                                _msg(lang, f"Zielseite antwortete mit HTTP {status_code}.", f"Target page returned HTTP {status_code}.")
                            )
                        if not any(ct in content_type for ct in ("text/html", "application/xhtml", "text/plain")):
                            raise UrlFetchError(
                                _msg(lang, "Zielseite liefert keinen lesbaren HTML- oder Textinhalt.", "Target URL did not return readable HTML or plain text.")
                            )
                        total = 0
                        async for chunk in resp.aiter_bytes(16_384):
                            if not chunk:
                                continue
                            remaining = MAX_FETCH_BYTES - total
                            if remaining <= 0:
                                bytes_truncated = True
                                break
                            if len(chunk) > remaining:
                                raw_chunks.append(chunk[:remaining])
                                total += remaining
                                bytes_truncated = True
                                break
                            raw_chunks.append(chunk)
                            total += len(chunk)
                        break
    except (ScanValidationError, UrlFetchError):
        raise
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise UrlFetchError(_msg(lang, "Zeitüberschreitung beim Abrufen der Zielseite (max. 10 Sekunden).", "Timed out while fetching target URL (max 10s).")) from exc
    except (httpx.InvalidURL, httpx.HTTPError, UnicodeError, ValueError, OSError) as exc:
        raise UrlFetchError(_msg(lang, "Zielseite konnte nicht abgerufen werden.", "Target page could not be fetched.")) from exc

    if not raw_chunks:
        raise UrlFetchError(_msg(lang, "Keine auswertbaren Inhalte von der Zielseite erhalten.", "No readable content received from target URL."))

    html = b"".join(raw_chunks).decode(encoding, errors="replace")

    if "text/plain" in content_type:
        full_txt = re.sub(r"\s+", " ", html).strip()
        txt_trunc = len(full_txt) > max_chars
        return current_url, urlparse(current_url).hostname or current_url, full_txt[:max_chars], (bytes_truncated or txt_trunc)

    title, extracted, txt_trunc = await asyncio.to_thread(extract_visible_text_from_html, html, max_chars)
    if len(extracted) < 10:
        raise UrlFetchError(
            _msg(
                lang,
                "Auf der Zielseite wurde kein auswertbarer Produkt- oder Werbetext gefunden (z. B. reine JS-App oder Login-Schranke).",
                "No readable product or marketing copy was found on the target page (e.g. JS-only app or login wall).",
            )
        )
    return current_url, title or (urlparse(current_url).hostname or ""), extracted, (bytes_truncated or txt_trunc)


def _chunk_long_segment(seg: str, abs_start: int, max_len: int = MAX_CHUNK_CHARS) -> list[tuple[str, int, int]]:
    """Split over-long run-on segments on whitespace/punctuation boundaries so NO tail text is ever silently cut (fixes CR-2!)."""
    if len(seg) <= max_len:
        return [(seg, abs_start, abs_start + len(seg))]
    chunks: list[tuple[str, int, int]] = []
    cursor = 0
    n = len(seg)
    while cursor < n:
        while cursor < n and seg[cursor].isspace():
            cursor += 1
        if cursor >= n:
            break
        end = min(n, cursor + max_len)
        if end < n:
            # Prefer splitting on separator or whitespace near end
            split_at = -1
            for sep in (" — ", " - ", "; ", ", ", " "):
                pos = seg.rfind(sep, cursor + max_len // 2, end)
                if pos != -1:
                    split_at = pos + len(sep)
                    break
            if split_at != -1:
                end = split_at
        piece = seg[cursor:end].strip()
        if piece:
            rel_pos = seg.find(piece, cursor)
            chunks.append((piece, abs_start + rel_pos, abs_start + rel_pos + len(piece)))
        cursor = end
    return chunks


def _split_sentences_safe(text: str) -> list[tuple[str, int, int]]:
    """Split text into sentences preserving exact character offsets, abbreviation/date safe, and chunking run-ons."""
    results: list[tuple[str, int, int]] = []

    for line_match in re.finditer(r"[^\n]+", text):
        line = line_match.group(0)
        base_off = line_match.start()
        seg_start = 0
        i = 0
        L = len(line)
        while i < L:
            ch = line[i]
            if ch in ".!?" and (i + 1 == L or line[i + 1].isspace()):
                cand = line[seg_start : i + 1]
                rest = line[i + 1 :]
                # Don't split on abbreviations (Nr., z. B., ca.) or German dates (27. September)
                if ch == "." and (
                    ABBREV_PAT.search(cand)
                    or (re.search(r"\b\d{1,2}\.$", cand) and GERMAN_DATE_FOLLOW_RE.match(rest))
                ):
                    i += 1
                    continue
                seg = cand.strip()
                if len(seg) >= 3:
                    local_pos = line.find(seg, seg_start)
                    results.extend(_chunk_long_segment(seg, base_off + local_pos))
                i += 1
                while i < L and line[i].isspace():
                    i += 1
                seg_start = i
                continue
            i += 1
        tail = line[seg_start:].strip()
        if len(tail) >= 3:
            local_pos = line.find(tail, seg_start)
            results.extend(_chunk_long_segment(tail, base_off + local_pos))
    return results


def segment_candidate_claims(text: str, max_claims: int = 12) -> tuple[list[ClaimSpan], int]:
    """Split text into ALL deduplicated sentences/chunks (no keyword blind spots, no silent 700-char drop!).

    Keyword-triggered segments are prioritized first when a long document exceeds max_claims,
    while preserving reading order for display. Returns (selected_spans, total_unique_segments).
    """
    cleaned = text.strip()
    if not cleaned:
        return [], 0

    raw_sents = _split_sentences_safe(cleaned)
    if not raw_sents:
        chunks = _chunk_long_segment(cleaned, 0)
        spans = [ClaimSpan(text=c, start=s, end=e, trigger_hit=bool(CLAIM_PRIORITY_RE.search(c))) for c, s, e in chunks]
        return spans[:max_claims], len(spans)

    unique: list[ClaimSpan] = []
    seen_norm: set[str] = set()
    for seg, start, end in raw_sents:
        norm = re.sub(r"\s+", " ", seg.lower()).strip()
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        unique.append(ClaimSpan(text=seg, start=start, end=end, trigger_hit=bool(CLAIM_PRIORITY_RE.search(seg))))

    total = len(unique)
    if total <= max_claims:
        return unique, total

    triggered = [s for s in unique if s.trigger_hit]
    others = [s for s in unique if not s.trigger_hit]
    chosen = (triggered + others)[:max_claims]
    chosen.sort(key=lambda s: s.start)
    return chosen, total


def _local_context_window(full_text: str, start: int, end: int, window_chars: int = 2400) -> str:
    """Return a surrounding window centered on the claim so proof near later claims is visible to reax-1.5 (fixes m-6)."""
    if len(full_text) <= window_chars:
        return full_text
    mid = (max(0, start) + max(0, end)) // 2
    half = window_chars // 2
    lo = max(0, mid - half)
    hi = lo + window_chars
    if hi > len(full_text):
        hi = len(full_text)
        lo = max(0, hi - window_chars)
    return full_text[lo:hi]


def build_reax_payload(claim_text: str, surrounding_context: str, model: str) -> dict[str, Any]:
    """Build a 3-question Decision Models /v1/systemone payload for reax-1.5 EU-TEE."""
    return {
        "model": model,
        "state": {
            "claim_sentence": claim_text[:900],
            "surrounding_copy": surrounding_context[:2400],
            "framework": "EU Directive (EU) 2024/825 (EmpCo) amending UCPD 2005/29/EC — distinct from the separate Green Claims proposal",
        },
        "questions": {
            "risk_level": {
                "type": "choice",
                "instructions": (
                    "Classify the EU Directive (EU) 2024/825 (EmpCo) greenwashing risk of claim_sentence in context. "
                    "Choose high_risk for blacklisted or high-risk claims: offset-based climate/CO2/carbon neutrality, "
                    "self-created/uncertified sustainability badges, vague generic environmental claims ('eco-friendly', "
                    "'climate friendly', 'good for the planet', 'green', 'sustainable', 'umweltfreundlich', 'klimafreundlich', "
                    "'nachhaltig', 'gut für den Planeten') without prominent concrete qualification, or unverified future net-zero pledges. "
                    "Choose evidence_needed for specific environmental claims (e.g. 'CO2-reduced', 'energy-efficient', recycled %) "
                    "that require product-specific substantiation or clearer scope limitation. "
                    "Choose low_risk for purely factual, non-environmental, or already narrowly scoped & certified statements."
                ),
                "criteria": {
                    "high_risk": "High EmpCo risk: offset-based neutrality claim, uncertified/in-house eco seal, vague generic green/climate-friendly/planet-friendly claim without concrete qualification, or future climate target without verified public plan.",
                    "evidence_needed": "Medium EmpCo risk: specific environmental or partial-product claim needing explicit proof, licence ID, or scope qualification.",
                    "low_risk": "Low EmpCo risk: non-environmental copy or narrow, concrete, scoped statement with clear certification/factual basis.",
                },
            },
            "empco_category": {
                "type": "choice",
                "instructions": "Identify the primary EU Directive (EU) 2024/825 (EmpCo) category that best applies to claim_sentence.",
                "criteria": {
                    "offsetting_neutrality": "Annex I No. 4c: Climate/CO2/carbon neutral, reduced, or positive impact claim based on emissions offsetting or compensation.",
                    "generic_claim": "Annex I No. 4a: Generic environmental claim (eco-friendly, climate friendly, good for the planet, green, sustainable, umweltfreundlich, klimafreundlich, nachhaltig, öko) without recognised excellent environmental performance or immediate specification.",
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
    lang: str = "de",
) -> dict[str, Any]:
    """Call POST /v1/systemone with model=reax-1.5 and S1-Region=eu. Never fabricates mock results."""
    if not settings.dm_api_key:
        raise UpstreamUnavailableError(
            _msg(lang, "EU-TEE API-Schlüssel ist noch nicht konfiguriert.", "EU-TEE API key is not configured yet."),
            status_code=503,
        )

    local_ctx = _local_context_window(full_context, claim.start, claim.end, window_chars=2400)
    payload = build_reax_payload(claim.text, local_ctx, settings.dm_model)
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
                _msg(lang, "EU-TEE-Auswertung (reax-1.5) hat das Zeitlimit überschritten. Bitte kurz erneut versuchen.", "EU-TEE inference (reax-1.5) timed out. Please retry shortly."),
                status_code=503,
            ) from exc
        except httpx.HTTPError as exc:
            last_err = exc
            if attempt == 0:
                await asyncio.sleep(1.0)
                continue
            raise UpstreamUnavailableError(
                _msg(lang, "Verbindung zur EU-TEE-API (reax-1.5) kurzzeitig gestört.", "Connection to EU-TEE API (reax-1.5) temporarily unavailable."),
                status_code=503,
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000)

        if resp.status_code == 503:
            if attempt == 0:
                await asyncio.sleep(1.5)
                continue
            raise UpstreamUnavailableError(
                _msg(lang, "EU-TEE-Kapazität (reax-1.5) ist kurzzeitig ausgelastet (HTTP 503). Bitte in wenigen Sekunden erneut versuchen.", "EU-TEE capacity (reax-1.5) is temporarily busy (HTTP 503). Please retry in a few seconds."),
                status_code=503,
            )
        if resp.status_code == 429:
            raise UpstreamUnavailableError(
                _msg(lang, "Kurzzeitiges Anfragelimit der EU-TEE-API erreicht (HTTP 429). Bitte einen Moment warten.", "Temporary EU-TEE API rate limit reached (HTTP 429). Please wait a moment."),
                status_code=503,
            )
        if resp.status_code >= 400:
            raise UpstreamUnavailableError(
                _msg(lang, f"EU-TEE-API meldete HTTP {resp.status_code}.", f"EU-TEE API returned HTTP {resp.status_code}."),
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

        if risk_choice == "low_risk" and not claim.trigger_hit:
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

    raise UpstreamUnavailableError(f"EU-TEE inference failed: {last_err}", status_code=503)


def _enrich_finding(raw: dict[str, Any], lang: str, idx: int) -> dict[str, Any]:
    cat = EMPCO_CRITERIA.get(raw["empco_category"], EMPCO_CRITERIA["other_or_factual"])
    is_en = lang == "en"
    risk_level = raw["risk_level"]
    per_se = bool(cat.get("per_se_ban")) and risk_level == "high_risk"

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
        "per_se_ban": per_se,
        "missing_evidence_probability": raw["missing_evidence_probability"],
        "missing_evidence_pct": round(raw["missing_evidence_probability"] * 100),
        "required_proof": cat["proof_en"] if is_en else cat["proof_de"],
        "checklist": cat["checklist_en"] if is_en else cat["checklist_de"],
        "request_id": raw["request_id"],
        "latency_ms": raw["latency_ms"],
    }


def csv_safe_cell(val: Any) -> str:
    """Neutralize spreadsheet formula injection (CWE-1236) in exported CSV cells."""
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def build_exports(report: dict[str, Any], lang: str) -> tuple[str, str]:
    """Create CSV (formula-safe) and Markdown checklists ready for marketing & legal review handoff."""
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
            "Per-se Ban / Proof Status" if is_en else "Per-se-Verbot / Beleg-Status",
            "Required Action" if is_en else "Erforderlicher Beleg / Hinweis",
            "Checklist" if is_en else "Prüf- & Überarbeitungsschritte",
            "Legal Review Status" if is_en else "Status Rechtsfreigabe",
        ]
    )
    for f in report["findings"]:
        proof_status = (
            ("Per-se ban (evidence does not cure)" if is_en else "Per-se-Verbot (Beleg heilt nicht)")
            if f.get("per_se_ban")
            else f"{f['missing_evidence_pct']}%"
        )
        writer.writerow(
            [
                csv_safe_cell(f["index"]),
                csv_safe_cell(f["risk_label"]),
                csv_safe_cell(f["risk_probability_pct"]),
                csv_safe_cell(f["empco_code"]),
                csv_safe_cell(f["quote"]),
                csv_safe_cell(proof_status),
                csv_safe_cell(f["required_proof"]),
                csv_safe_cell(" | ".join(f["checklist"])),
                "OPEN",
            ]
        )
    csv_text = buf.getvalue()

    cov = report.get("coverage") or {}
    cov_line = (
        f"{cov.get('checked', 0)} of {cov.get('total', 0)} segments checked{' (partial)' if not cov.get('complete') else ' (complete)'}"
        if is_en
        else f"{cov.get('checked', 0)} von {cov.get('total', 0)} Abschnitten geprüft{' (Teilprüfung)' if not cov.get('complete') else ' (vollständig)'}"
    )
    lines = [
        f"# ClaimCheck EU — {'EU Directive 2024/825 (EmpCo) Preflight Checklist' if is_en else 'EU-EmpCo (2024/825) Vorprüf-Protokoll'}",
        "",
        f"- **{'Summary' if is_en else 'Zusammenfassung'}:** {report['counts']['high_risk']} {'High Risk' if is_en else 'Hochrisiko'} · {report['counts']['evidence_needed']} {'Evidence Missing' if is_en else 'Beleg fehlt'} · {report['counts']['low_risk']} {'Low Risk' if is_en else 'Unkritisch'} ({cov_line})",
        f"- **{'Model / Processing' if is_en else 'Modell / Verarbeitung'}:** `{report['engine']['model']}` ({report['engine']['tier'].upper()}{'-TEE' if report['engine'].get('tee') else ''}, Zero-Retention)",
        f"- **{'Disclaimer' if is_en else 'Hinweis'}:** {'Preflight workflow output only — not legal advice. Final approval rests with human reviewers / counsel.' if is_en else 'Technische Vorprüfung — keine Rechtsberatung. Finale Freigabe erfolgt durch Mensch bzw. Rechtsberatung.'}",
        "",
    ]
    for f in report["findings"]:
        lines.append(f"## {f['index']}. [{f['risk_label']} · {f['risk_probability_pct']}%] {f['empco_code']}")
        lines.append(f"> {f['quote']}")
        lines.append("")
        lines.append(f"- **{'Assessment' if is_en else 'Einordnung'}:** {f['required_proof']}")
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
    max_claims: int = 12,
    dm_transport: httpx.AsyncBaseTransport | None = None,
    fetch_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute end-to-end EU-EmpCo preflight scan against live reax-1.5 EU-TEE."""
    t_start = time.perf_counter()
    source_meta: dict[str, str] = {"mode": mode}
    source_truncated = False

    if mode == "url":
        if not url:
            raise ScanValidationError(_msg(lang, "Bitte eine Shop- oder Produkt-URL eingeben.", "Please enter a shop or product URL."))
        final_url, page_title, analyzed_text, source_truncated = await fetch_url_text(
            url, lang=lang, max_chars=settings.max_text_chars, transport=fetch_transport
        )
        source_meta["url"] = final_url
        source_meta["title"] = page_title
    elif mode == "text":
        analyzed_text = (text or "").strip()
        if len(analyzed_text) < 12:
            raise ScanValidationError(
                _msg(
                    lang,
                    "Bitte mindestens 12 Zeichen Produkt- oder Werbetext eingeben.",
                    "Please enter at least 12 characters of product or ad copy.",
                )
            )
        # Reject over-length text with HTTP 400 instead of silently truncating (fixes CR-2!)
        if len(analyzed_text) > settings.max_text_chars:
            raise ScanValidationError(
                _msg(
                    lang,
                    f"Der Text überschreitet das Limit von {settings.max_text_chars:,} Zeichen (aktuell {len(analyzed_text):,}). Bitte in zwei Prüfungen aufteilen.".replace(",", "."),
                    f"Text exceeds the {settings.max_text_chars:,} character limit (received {len(analyzed_text):,}). Please split into two scans.",
                )
            )
    else:
        raise ScanValidationError(_msg(lang, "Ungültiger Scan-Modus (erlaubt: text oder url).", "Invalid scan mode (allowed: text or url)."))

    candidates, total_sentences = segment_candidate_claims(analyzed_text, max_claims=max_claims)
    sem = asyncio.Semaphore(max(1, min(settings.dm_max_concurrency, 3)))

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.dm_timeout_seconds, connect=10.0),
        transport=dm_transport,
    ) as client:

        async def _eval(sp: ClaimSpan) -> dict[str, Any]:
            async with sem:
                return await score_claim_reax(client, settings, sp, analyzed_text, lang=lang)

        raw_results = await asyncio.gather(*[_eval(c) for c in candidates])

    raw_results.sort(key=lambda r: r["start"])
    findings = [_enrich_finding(r, lang, i + 1) for i, r in enumerate(raw_results)]

    counts = {
        "high_risk": sum(1 for f in findings if f["risk_level"] == "high_risk"),
        "evidence_needed": sum(1 for f in findings if f["risk_level"] == "evidence_needed"),
        "low_risk": sum(1 for f in findings if f["risk_level"] == "low_risk"),
        "total": len(findings),
    }
    complete = (len(findings) >= total_sentences) and (not source_truncated)

    partial_suffix_en = " (Partial Check — source truncated)" if source_truncated else " (Partial Check)"
    partial_suffix_de = " (Teilprüfung — Quelle gekürzt)" if source_truncated else " (Teilprüfung)"

    if counts["high_risk"] > 0:
        overall_level = "high_risk"
        base_lbl = "High Risk — Review Required" if lang == "en" else "Hochrisiko — vor Veröffentlichung prüfen"
        overall_label = base_lbl + ("" if complete else (partial_suffix_en if lang == "en" else partial_suffix_de))
    elif counts["evidence_needed"] > 0:
        overall_level = "evidence_needed"
        base_lbl = "Substantiation Needed" if lang == "en" else "Belege / Eingrenzung erforderlich"
        overall_label = base_lbl + ("" if complete else (partial_suffix_en if lang == "en" else partial_suffix_de))
    elif not complete:
        overall_level = "evidence_needed"
        if source_truncated:
            overall_label = (
                f"Partial Check (source truncated, {len(findings)} of {total_sentences} segments): no risks in checked portion"
                if lang == "en"
                else f"Teilprüfung (Quelle gekürzt, {len(findings)} von {total_sentences} Abschnitten): keine Signale im geprüften Teil"
            )
        else:
            overall_label = (
                f"Partial Check ({len(findings)} of {total_sentences} segments): no risks in checked portion"
                if lang == "en"
                else f"Teilprüfung ({len(findings)} von {total_sentences} Abschnitten): keine Signale im geprüften Teil"
            )
    else:
        overall_level = "low_risk"
        overall_label = "No Critical EmpCo Flags Detected" if lang == "en" else "Keine kritischen EmpCo-Signale erkannt"

    total_ms = round((time.perf_counter() - t_start) * 1000)
    first_raw = raw_results[0] if raw_results else {}
    answering_model = str(first_raw.get("model") or settings.dm_model)
    is_tee = answering_model in {"reax-1.5", "reax-1.5-tee"} or answering_model.endswith("-tee")

    report: dict[str, Any] = {
        "source": source_meta,
        "analyzed_text_preview": analyzed_text[:4000],
        "coverage": {
            "checked": len(findings),
            "total": total_sentences,
            "max_claims": max_claims,
            "complete": complete,
            "truncated": source_truncated,
        },
        "overall": {
            "level": overall_level,
            "label": overall_label,
        },
        "counts": counts,
        "findings": findings,
        "engine": {
            "model": answering_model,
            "model_version": first_raw.get("model_version") or "",
            "tier": first_raw.get("tier") or settings.dm_region,
            "tee": is_tee,
            "zero_retention": True,
            "request_ids": [r["request_id"] for r in raw_results if r.get("request_id")],
            "total_input_tokens": sum(int(r.get("input_tokens") or 0) for r in raw_results),
            "total_latency_ms": total_ms,
        },
        "legal_notice": (
            "Preflight workflow output based on adopted EU Directive (EU) 2024/825 (EmpCo, applying since 27 Sept 2026), distinct from the separate Green Claims proposal. Not legal advice — human/legal sign-off required."
            if lang == "en"
            else "Technische Vorprüfung anhand der seit 27. September 2026 geltenden EU-EmpCo-Richtlinie (EU) 2024/825 (getrennt vom separaten Green-Claims-Richtlinienvorschlag). Keine Rechtsberatung — finale Freigabe durch Mensch bzw. Rechtsberatung erforderlich."
        ),
    }
    csv_export, md_export = build_exports(report, lang)
    report["exports"] = {
        "csv": csv_export,
        "markdown": md_export,
    }
    return report
