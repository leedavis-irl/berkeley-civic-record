"""Data layer for the Berkeley civic connector.

All sources are public City of Berkeley records, verified live Dec 21, 2026
(see ../DESIGN.md and ~/workspace/research_notes/berkeley-civic-sources-20261221/report.md).

- Meetings / agendas / votes: berkeleyca.gov (Drupal site + PDF annotated agendas)
- City datasets: data.cityofberkeley.info (Socrata SODA API)
- Campaign finance: City Clerk page (pointer links only; NetFile is JS-only, no API)

Nothing here authenticates, and nothing about callers is stored. The only
writes are a local cache of public documents (PDFs and their extracted text).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import httpx
from pypdf import PdfReader

# --------------------------------------------------------------------------
# Jurisdiction config — Berkeley is instance #1. The Socrata layer is already
# domain-parameterized; a new jurisdiction = new config + a meetings adapter.
# --------------------------------------------------------------------------
JURISDICTION = {
    "name": "Berkeley, California",
    "socrata_domain": "data.cityofberkeley.info",
    "datasets": {
        "311": "p88g-6gs2",
        "business_licenses": "rwnf-bu3w",
        "restaurant_inspections": "izax-e46a",
        "operating_budget": "gy8t-iqc4",
    },
    "agendas_index_url": "https://berkeleyca.gov/your-government/city-council/city-council-agendas",
    "site_base": "https://berkeleyca.gov",
    "campaign_finance_url": "https://berkeleyca.gov/your-government/elections/campaign-finance",
    "budget_books_url": "https://berkeleyca.gov/your-government/financial-information/city-budget",
    "netfile_url": "https://www.netfile.com/agency/brk/",
}

UA = {"User-Agent": "BerkeleyCivicConnector/0.1 (public-data MCP server; contact via GitHub repo)"}
HTTP_TIMEOUT = 45.0

CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/tmp/civic-connector-cache"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Small HTTP + cache helpers
# --------------------------------------------------------------------------
def _get(url: str, **kw) -> httpx.Response:
    # trust_env=False: the server must behave identically locally and hosted,
    # unaffected by ambient proxy environment variables.
    with httpx.Client(headers=UA, timeout=HTTP_TIMEOUT, follow_redirects=True,
                      trust_env=False) as client:
        r = client.get(url, **kw)
        r.raise_for_status()
        return r


def _cache_path(key: str, suffix: str) -> Path:
    return CACHE_DIR / (hashlib.sha256(key.encode()).hexdigest()[:24] + suffix)


def cached_text(url: str, ttl_seconds: int, suffix: str = ".html") -> str:
    """Fetch a URL as text, cached on disk for ttl_seconds."""
    p = _cache_path(url, suffix)
    if p.exists() and (time.time() - p.stat().st_mtime) < ttl_seconds:
        return p.read_text(encoding="utf-8", errors="replace")
    text = _get(url).text
    p.write_text(text, encoding="utf-8")
    return text


class _TextStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag in ("p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    s = _TextStripper()
    s.feed(html)
    return re.sub(r"\n{3,}", "\n\n", "".join(s.parts))


def normalize(text: str) -> str:
    """Collapse whitespace and unify punctuation so PDF text is regex-stable."""
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("–", "-").replace("—", "-")
    text = text.replace("­", "")
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------
# Meetings: agendas index + detail pages
# --------------------------------------------------------------------------
_DETAIL_RE = re.compile(r"/city-council-agendas/city-council-(\d{4}-\d{2}-\d{2})(-\d+)?$")
_EAGENDA_RE = re.compile(r"city-council-([a-z-]+?)-meeting-eagenda-")
_PDF_RE = re.compile(r"/city-council-meetings/(\d{4}-\d{2}-\d{2})[^\"']*\.pdf", re.I)


_MONTHS = {m_: i + 1 for i, m_ in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"])}


def _abs(href: str) -> str:
    return JURISDICTION["site_base"] + href if href.startswith("/") else href


def list_meetings() -> list[dict]:
    """Parse the agendas index into meeting records, newest first.

    Two passes: collect meeting detail records and, per date, the loose
    documents (eAgendas, PDFs). Then route documents to meetings — when a
    date has both a regular and a special meeting, documents whose names say
    "Special" go to the suffixed (special) meeting record.
    """
    html = cached_text(JURISDICTION["agendas_index_url"], ttl_seconds=3600)
    hrefs = [h.replace("%20", " ") for h in re.findall(r'href="([^"]+)"', html)]
    meetings: dict[str, dict] = {}
    docs: dict[str, list[dict]] = {}
    for href in hrefs:
        m = _DETAIL_RE.search(href)
        if m:
            key = m.group(1) + (m.group(2) or "")
            meetings.setdefault(key, {
                "date": m.group(1), "detail_url": _abs(href),
                "eagenda_url": None, "packet_pdf_url": None,
                "annotated_agenda_pdf_url": None, "type": "Regular",
                "_suffixed": bool(m.group(2)),
            })
            continue
        pm = _PDF_RE.search(href)
        if pm:
            low = href.lower()
            kind = "annotated_agenda_pdf_url" if "annotated" in low else "packet_pdf_url"
            docs.setdefault(pm.group(1), []).append(
                {"field": kind, "url": _abs(href), "special": "special" in low,
                 "closed": "closed" in low})
            continue
        em = _EAGENDA_RE.search(href)
        if em:
            sm = re.search(r"eagenda-([a-z]+)-(\d{1,2})-(\d{4})", href)
            if sm and sm.group(1) in _MONTHS:
                d = f"{sm.group(3)}-{_MONTHS[sm.group(1)]:02d}-{int(sm.group(2)):02d}"
                slug = em.group(1)
                docs.setdefault(d, []).append(
                    {"field": "eagenda_url", "url": _abs(href),
                     "special": "special" in slug, "closed": "closed" in slug})
    for d, doc_list in docs.items():
        same_day = [r for r in meetings.values() if r["date"] == d]
        if not same_day:
            continue
        regular = next((r for r in same_day if not r["_suffixed"]), same_day[0])
        special = next((r for r in same_day if r["_suffixed"]), regular)
        for doc in doc_list:
            target = special if (doc["special"] and len(same_day) > 1) else regular
            if target[doc["field"]] is None:
                target[doc["field"]] = doc["url"]
            if doc["special"]:
                target["type"] = "Special Closed" if doc["closed"] else "Special"
    for rec in meetings.values():
        rec.pop("_suffixed", None)
    return sorted(meetings.values(),
                  key=lambda r: (r["date"], r["detail_url"]), reverse=True)


def meeting_video_links(detail_url: str) -> dict:
    """Granicus stream / MP4 / MP3 links from a meeting detail page."""
    html = cached_text(detail_url, ttl_seconds=3600)
    links = {"video_stream_url": None, "video_mp4_url": None, "video_mp3_url": None}
    for href in re.findall(r'href="([^"]+)"', html):
        if "granicus.com/MediaPlayer" in href:
            links["video_stream_url"] = href
        elif href.endswith(".mp4"):
            links["video_mp4_url"] = href
        elif href.endswith(".mp3"):
            links["video_mp3_url"] = href
    return links


# --------------------------------------------------------------------------
# Annotated agendas: PDF download, text extraction, vote parsing
# --------------------------------------------------------------------------
def annotated_agenda_text(meeting_date: str, pdf_url: str) -> str:
    """Extracted, normalized text of an annotated agenda PDF (cached)."""
    txt_path = _cache_path(pdf_url, ".txt")
    if txt_path.exists():
        return txt_path.read_text(encoding="utf-8", errors="replace")
    pdf_path = _cache_path(pdf_url, ".pdf")
    if not pdf_path.exists():
        pdf_path.write_bytes(_get(pdf_url).content)
    reader = PdfReader(str(pdf_path))
    raw = "\n".join((page.extract_text() or "") for page in reader.pages)
    text = normalize(raw)
    txt_path.write_text(text, encoding="utf-8")
    return text


_TALLY_SEGMENTS_RE = re.compile(
    r"Vote:\s*((?:Ayes|Noes)\s*-.*?Absent\s*-\s*[^.;]+)\.", re.S)
_TALLY_ALL_AYES_RE = re.compile(r"Vote:\s*(All Ayes)\.")
_ACTION_START_RE = re.compile(r"(Action:\s*M/S/|M/S/(?:C|Carried|Failed|F)\s*\()")
_HEADER_RE = re.compile(
    r"(?:Action:\s*)?M/S/(C|Carried|Failed|F)\s*\(\s*([^/)]+?)\s*/\s*([^)]+?)\s*\)\s*(.*)", re.S)
_ITEM_RE = re.compile(r"(?:^|\s)(\d{1,2})\.\s+([A-Z][^:]{5,140}?)(?=\s+From:)")


def _parse_tally(tally: str) -> dict:
    out: dict[str, list[str] | str] = {"ayes": [], "noes": [], "abstain": [], "absent": []}
    if tally.strip().lower().startswith("all ayes"):
        out["ayes"] = "All Ayes (as recorded; not expanded to names)"
        out["raw"] = tally.strip()
        return out
    for seg in tally.split(";"):
        seg = seg.strip()
        m = re.match(r"(Ayes|Noes|Abstain|Absent)\s*-\s*(.*)", seg, re.I | re.S)
        if not m:
            continue
        names = [n.strip() for n in m.group(2).split(",")]
        names = [n for n in names if n and n.lower() != "none"]
        out[m.group(1).lower()] = names
    out["raw"] = tally.strip()
    return out


def parse_votes(text: str, meeting_date: str, source_url: str) -> tuple[list[dict], list[str]]:
    """Extract vote records from normalized annotated-agenda text.

    Returns (records, unparsed) — tallies that matched a Vote: line but whose
    motion header could not be parsed are returned as records with the raw
    action text; nothing is silently dropped.
    """
    # Collect tally matches from both patterns, in document order.
    matches = []
    for m in _TALLY_SEGMENTS_RE.finditer(text):
        matches.append((m.start(), m.end(), m.group(1)))
    for m in _TALLY_ALL_AYES_RE.finditer(text):
        if not any(s <= m.start() < e for s, e, _ in matches):
            matches.append((m.start(), m.end(), m.group(1)))
    matches.sort()

    records: list[dict] = []
    unparsed: list[str] = []
    prev_end = 0
    for start, end, tally in matches:
        # Skip "First Reading Vote: All Ayes" lines inside item recommendations.
        if "First Reading" in text[max(0, start - 16):start]:
            prev_end = end
            continue
        region = text[prev_end:start]
        starts = list(_ACTION_START_RE.finditer(region))
        action_text = None
        item_title = None
        if starts:
            a_start = starts[-1].start()
            action_text = region[a_start:].strip()
            before = region[:a_start]
            items = list(_ITEM_RE.finditer(before))
            if items:
                item_title = f"{items[-1].group(1)}. {items[-1].group(2).strip()}"
        rec: dict = {
            "meeting_date": meeting_date,
            "item": item_title,
            "action": action_text,
            "source_url": source_url,
        }
        hdr = _HEADER_RE.match(action_text) if action_text else None
        if hdr:
            result_word = {"C": "Carried", "F": "Failed"}.get(hdr.group(1), hdr.group(1))
            rec.update({
                "result": result_word,
                "mover": hdr.group(2).strip(),
                "seconder": hdr.group(3).strip(),
                "motion": hdr.group(4).strip(),
            })
        else:
            rec.update({"result": None, "mover": None, "seconder": None, "motion": None})
            if action_text:
                unparsed.append(action_text[:200])
        rec["vote"] = _parse_tally(tally)
        records.append(rec)
        prev_end = end
    return records, unparsed


def get_votes_for_meeting(meeting: dict) -> tuple[list[dict], list[str], str | None]:
    """(records, unparsed, error) for one meeting record."""
    url = meeting.get("annotated_agenda_pdf_url")
    if not url:
        return [], [], "no annotated agenda published yet"
    cache_file = _cache_path(url, ".votes.json")
    if cache_file.exists():
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        return data["records"], data["unparsed"], None
    try:
        text = annotated_agenda_text(meeting["date"], url)
    except Exception as exc:  # noqa: BLE001 — surfaced to caller as data
        return [], [], f"could not download/extract annotated agenda: {exc}"
    records, unparsed = parse_votes(text, meeting["date"], url)
    cache_file.write_text(json.dumps({"records": records, "unparsed": unparsed}),
                          encoding="utf-8")
    return records, unparsed, None


# --------------------------------------------------------------------------
# Socrata (SODA) client
# --------------------------------------------------------------------------
def soda(dataset_key: str, params: dict) -> list[dict]:
    ds = JURISDICTION["datasets"][dataset_key]
    url = f"https://{JURISDICTION['socrata_domain']}/resource/{ds}.json"
    token = os.environ.get("SOCRATA_APP_TOKEN")
    headers = dict(UA)
    if token:
        headers["X-App-Token"] = token
    with httpx.Client(headers=headers, timeout=HTTP_TIMEOUT, trust_env=False) as client:
        r = client.get(url, params=params)
        r.raise_for_status()
        return r.json()


def _like(column: str, value: str) -> str:
    safe = value.replace("'", "''").replace("%", "").replace(";", "")
    return f"upper({column}) like '%{safe.upper()}%'"


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------
# Campaign finance pointer page
# --------------------------------------------------------------------------
CF_FALLBACK_LINKS = [
    {
        "title": "NetFile public portal — Berkeley campaign filings (Form 460)",
        "url": JURISDICTION["netfile_url"],
        "what_you_find_there": "Each committee's filed disclosure statements (Form 460): total contributions received, expenditures, cash on hand, per reporting period. This is the only place committee totals are published. The portal is a JavaScript application with no public API, so this connector links to it rather than reading it.",
    },
    {
        "title": "Berkeley City Clerk — Campaign Finance page",
        "url": JURISDICTION["campaign_finance_url"],
        "what_you_find_there": "How Berkeley campaign finance works, links to the NetFile portal, the published list of campaign contributions of $50 or more for the Nov 3, 2026 election, and the Public Financing Matching Funds Report.",
    },
]


def campaign_finance_links() -> tuple[list[dict], bool]:
    """Live-extract the Clerk page's finance links; fall back to stable URLs.

    Returns (links, live_verified).
    """
    try:
        html = cached_text(JURISDICTION["campaign_finance_url"], ttl_seconds=900)
    except Exception:  # noqa: BLE001
        return CF_FALLBACK_LINKS, False
    found: list[dict] = []
    seen: set[str] = set()
    for href, label in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        text_label = re.sub(r"<[^>]+>", "", label).strip()
        if any(j in href for j in ("addtoany", "mailto:", "#", "javascript:")):
            continue
        if text_label.lower() in ("share", "print", "email", ""):
            continue
        low = (href + " " + text_label).lower()
        if not any(k in low for k in ("netfile", "matching", "contribution", "campaign")):
            continue
        url = href if href.startswith("http") else JURISDICTION["site_base"] + href
        if url in seen:
            continue
        seen.add(url)
        if "netfile" in low:
            what = "Form 460 filings per committee (totals raised/spent). JavaScript portal; linked, not read by this connector."
        elif "matching" in low:
            what = "Public Financing Matching Funds Report (Clerk's PDF): per-committee public matching disbursements and returns under Berkeley's 6-to-1 program."
        elif "contribution" in low:
            what = "Published list of campaign contributions of $50 or more (PDF), compiled by the City Clerk."
        else:
            what = "Campaign finance resource linked from the City Clerk's page."
        found.append({"title": text_label or url, "url": url, "what_you_find_there": what})
    if not found:
        return CF_FALLBACK_LINKS, False
    # Always keep the two canonical doors first if extraction missed them.
    urls = {f["url"] for f in found}
    merged = [f for f in CF_FALLBACK_LINKS if f["url"] not in urls] + found
    return merged, True


def today() -> date:
    return date.today()
