"""Berkeley Civic Connector — MCP server (v1).

Read-only tools over public City of Berkeley records:
  1. upcoming_meetings          — council meetings + agenda/packet/video links
  2. agenda_search              — full-text search of eAgendas + annotated agendas
  3. vote_lookup                — votes parsed from annotated-agenda PDFs
  4. get_311_cases / lookup_business_license / get_restaurant_inspection /
     get_budget_lines           — Socrata (SODA) dataset queries
  5. campaign_finance           — pointer to NetFile + Clerk publications

No authentication, no user data stored. See ../PRD.md and ../DESIGN.md.
Run:  python app.py   (Streamable HTTP on 0.0.0.0:$PORT, default 7860, path /mcp)
"""

from __future__ import annotations

import os
import re
from datetime import date

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import PlainTextResponse

import sources
from sources import JURISDICTION

PORT = int(os.environ.get("PORT", "7860"))

mcp = FastMCP(
    "Berkeley Civic Record",
    stateless_http=True,
    host="0.0.0.0",
    port=PORT,
)


@mcp.custom_route(
    "/.well-known/muse-challenge/a4d80213a5170f0ff6f0614a8a47968e88170cc946e0132d7e7b003c85f425a1",
    methods=["GET"],
)
async def muse_challenge(_: Request) -> PlainTextResponse:
    # Muse connector host-ownership verification (Dec 23, 2026 submission).
    return PlainTextResponse(
        "muse-challenge=a4d80213a5170f0ff6f0614a8a47968e88170cc946e0132d7e7b003c85f425a1"
    )


@mcp.custom_route("/", methods=["GET"])
async def root(_: Request) -> PlainTextResponse:
    return PlainTextResponse(
        "Berkeley Civic Record — a read-only MCP connector for public City of "
        "Berkeley records (council meetings, agendas, votes, 311 cases, business "
        "licenses, restaurant inspections, budget lines, campaign-finance links). "
        "MCP endpoint: /mcp. No user data is collected or stored. "
        "Independent community project; not affiliated with the City of Berkeley."
    )


def _err(source: str, exc: Exception) -> dict:
    return {"error": f"Could not read source: {exc}", "source": source}


# ---------------------------------------------------------------------------
# Tool 1 — upcoming meetings
# ---------------------------------------------------------------------------
@mcp.tool()
def upcoming_meetings(limit: int = 5) -> dict:
    """List Berkeley City Council meetings with agenda, packet, and video links.

    Returns meetings on/after today first if any are posted; otherwise the most
    recent past meetings, with a note that no future meeting is currently posted.
    """
    limit = max(1, min(limit, 15))
    try:
        meetings = sources.list_meetings()
    except Exception as exc:  # noqa: BLE001
        return _err(JURISDICTION["agendas_index_url"], exc)
    if not meetings:
        return {"error": "No meetings could be parsed from the agendas index.",
                "source": JURISDICTION["agendas_index_url"]}
    today_str = date.today().isoformat()
    future = [m for m in meetings if m["date"] >= today_str]
    chosen = (future[:limit] if future else meetings[:limit])
    note = None
    if not future:
        note = ("No future City Council meeting is currently posted on the "
                "agendas index; showing the most recent meetings. The city's "
                "meeting schedule is at " + JURISDICTION["agendas_index_url"])
    out = []
    for m in chosen:
        rec = dict(m)
        try:
            rec.update(sources.meeting_video_links(m["detail_url"]))
        except Exception:  # noqa: BLE001 — video links are best-effort
            rec.update({"video_stream_url": None, "video_mp4_url": None,
                        "video_mp3_url": None})
        out.append(rec)
    return {"meetings": out, "note": note, "source": JURISDICTION["agendas_index_url"]}


# ---------------------------------------------------------------------------
# Tool 2 — agenda search
# ---------------------------------------------------------------------------
@mcp.tool()
def agenda_search(query: str, meetings_back: int = 8) -> dict:
    """Search recent Berkeley council eAgendas and annotated agendas for text.

    query: a word or phrase (case-insensitive). meetings_back: how many recent
    meetings to search (default 8, max 24). Returns matching excerpts with the
    meeting date and source URL for each hit.
    """
    meetings_back = max(1, min(meetings_back, 24))
    q = query.strip().lower()
    if not q:
        return {"error": "query must not be empty"}
    try:
        meetings = sources.list_meetings()[:meetings_back]
    except Exception as exc:  # noqa: BLE001
        return _err(JURISDICTION["agendas_index_url"], exc)
    matches, skipped = [], []
    for m in meetings:
        docs = []
        if m.get("eagenda_url"):
            docs.append(("eAgenda", m["eagenda_url"], "html"))
        if m.get("annotated_agenda_pdf_url"):
            docs.append(("Annotated Agenda", m["annotated_agenda_pdf_url"], "pdf"))
        for doc_name, url, kind in docs:
            try:
                if kind == "html":
                    text = sources.normalize(sources.html_to_text(
                        sources.cached_text(url, ttl_seconds=86400)))
                else:
                    text = sources.annotated_agenda_text(m["date"], url)
            except Exception as exc:  # noqa: BLE001
                skipped.append({"meeting_date": m["date"], "document": doc_name,
                                "reason": str(exc)})
                continue
            low = text.lower()
            start = 0
            while True:
                i = low.find(q, start)
                if i < 0:
                    break
                excerpt = text[max(0, i - 220): i + len(q) + 220]
                matches.append({"meeting_date": m["date"], "document": doc_name,
                                "excerpt": "…" + excerpt + "…", "source_url": url})
                start = i + len(q)
                if len(matches) >= 40:
                    break
    return {"query": query, "meetings_searched": len(meetings),
            "match_count": len(matches), "matches": matches, "skipped": skipped}


# ---------------------------------------------------------------------------
# Tool 3 — vote lookup
# ---------------------------------------------------------------------------
def _member_key(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower().replace("'", ""))


@mcp.tool()
def vote_lookup(member: str = "", topic: str = "", meeting_date: str = "",
                meetings_back: int = 6) -> dict:
    """Look up recorded Berkeley City Council votes from annotated agendas.

    member: councilmember last name (e.g. "Tregub") — filters to votes where
    that member appears, and adds their Aye/No/Abstain/Absent tally.
    topic: keywords matched against the motion text (e.g. "Corridors Zoning").
    meeting_date: YYYY-MM-DD to restrict to a single meeting.
    meetings_back: how many recent meetings to parse otherwise (default 6).
    """
    meetings_back = max(1, min(meetings_back, 24))
    try:
        meetings = sources.list_meetings()
    except Exception as exc:  # noqa: BLE001
        return _err(JURISDICTION["agendas_index_url"], exc)
    if meeting_date:
        meetings = [m for m in meetings if m["date"] == meeting_date]
        if not meetings:
            return {"error": f"No council meeting found on {meeting_date} in the agendas index.",
                    "source": JURISDICTION["agendas_index_url"]}
    else:
        meetings = [m for m in meetings if m.get("annotated_agenda_pdf_url")][:meetings_back]

    records, skipped, unparsed_all = [], [], []
    for m in meetings:
        recs, unparsed, error = sources.get_votes_for_meeting(m)
        if error:
            skipped.append({"meeting_date": m["date"], "reason": error})
            continue
        records.extend(recs)
        unparsed_all.extend({"meeting_date": m["date"], "action_start": u} for u in unparsed)

    mk = _member_key(member) if member else ""
    topic_l = topic.lower().strip()

    def member_in(names, key) -> bool:
        if isinstance(names, str):
            return False
        return any(_member_key(n) == key for n in names)

    filtered = []
    tally = {"aye": 0, "no": 0, "abstain": 0, "absent": 0, "all_ayes_records": 0}
    for r in records:
        v = r["vote"]
        if topic_l:
            hay = ((r.get("action") or "") + " " + (r.get("item") or "")).lower()
            if topic_l not in hay:
                continue
        if mk:
            hit = None
            for cat, tcat in (("ayes", "aye"), ("noes", "no"),
                              ("abstain", "abstain"), ("absent", "absent")):
                if member_in(v.get(cat), mk):
                    hit = tcat
                    break
            if hit:
                tally[hit] += 1
            elif isinstance(v.get("ayes"), str):
                tally["all_ayes_records"] += 1
                hit = "all_ayes"
            if not hit:
                continue
            r = dict(r)
            r["member_vote"] = hit
        filtered.append(r)

    out = {"records": filtered, "record_count": len(filtered),
           "meetings_parsed": [m["date"] for m in meetings],
           "skipped_meetings": skipped, "unparsed_votes": unparsed_all}
    if mk:
        out["member"] = member
        out["member_tally"] = tally
        out["tally_note"] = ("all_ayes_records counts 'Vote: All Ayes' records, which "
                              "were not expanded to names and are not included in the "
                              "aye/no counts.")
    return out


# ---------------------------------------------------------------------------
# Tool 4 — Socrata dataset queries
# ---------------------------------------------------------------------------
@mcp.tool()
def get_311_cases(street: str = "", category: str = "", since: str = "",
                  until: str = "", limit: int = 10) -> dict:
    """Count and sample Berkeley 311 service-request cases (Socrata).

    street: street name fragment, e.g. "Oxford". category: case type fragment,
    e.g. "Trash". since/until: YYYY-MM-DD (default: current calendar year).
    Returns the total count, a per-category breakdown, status breakdown, and
    the most recent matching cases.
    """
    limit = max(1, min(limit, 50))
    year = date.today().year
    since = since or f"{year}-01-01"
    until = until or f"{year}-12-31"
    where = [f"date_opened between '{since}T00:00:00' and '{until}T23:59:59'"]
    if street:
        where.append(sources._like("street_address", street))
    if category:
        where.append(sources._like("case_request", category))
    where_sql = " AND ".join(where)
    base = f"https://{JURISDICTION['socrata_domain']}/resource/{JURISDICTION['datasets']['311']}.json"
    try:
        total = sources.soda("311", {"$select": "count(case_id) as n", "$where": where_sql})
        by_cat = sources.soda("311", {"$select": "case_request, count(case_id) as n",
                                      "$where": where_sql, "$group": "case_request",
                                      "$order": "n DESC", "$limit": 25})
        by_status = sources.soda("311", {"$select": "case_status, count(case_id) as n",
                                         "$where": where_sql, "$group": "case_status",
                                         "$order": "n DESC"})
        recent = sources.soda("311", {"$where": where_sql, "$order": "date_opened DESC",
                                      "$limit": limit})
    except Exception as exc:  # noqa: BLE001
        return _err(base, exc)
    return {
        "filter": {"street": street or None, "category": category or None,
                   "since": since, "until": until},
        "total_count": int(total[0]["n"]) if total else 0,
        "by_category": [{"category": r["case_request"], "count": int(r["n"])} for r in by_cat],
        "by_status": [{"status": r["case_status"], "count": int(r["n"])} for r in by_status],
        "recent_cases": [{
            "case_id": r.get("case_id"), "date_opened": (r.get("date_opened") or "")[:10],
            "category": r.get("case_request"), "status": r.get("case_status"),
            "street_address": r.get("street_address"),
        } for r in recent],
        "source": base, "dataset": "311 Cases (updated daily by the City of Berkeley)",
    }


@mcp.tool()
def lookup_business_license(name: str) -> dict:
    """Find Berkeley business license records by business name or DBA fragment.

    Note: the city's dataset publishes no license status or expiry field, so a
    result shows a registered business record — it is not proof of a currently
    valid license.
    """
    if not name.strip():
        return {"error": "name must not be empty"}
    where = f"({sources._like('dba', name)}) OR ({sources._like('b1_business_name', name)})"
    base = f"https://{JURISDICTION['socrata_domain']}/resource/{JURISDICTION['datasets']['business_licenses']}.json"
    try:
        rows = sources.soda("business_licenses",
                            {"$where": where, "$limit": 25, "$order": "dba"})
        match_mode = "name contains the full search phrase"
        if not rows and len(name.split()) > 1:
            # Fall back to the longest word (e.g. "Chez Panisse" -> "Panisse")
            # so a business filed under a shorter DBA still surfaces.
            word = max(name.split(), key=len)
            where = f"({sources._like('dba', word)}) OR ({sources._like('b1_business_name', word)})"
            rows = sources.soda("business_licenses",
                                {"$where": where, "$limit": 25, "$order": "dba"})
            match_mode = (f"no record contains the full phrase '{name}'; "
                          f"showing records matching the word '{word}'")
    except Exception as exc:  # noqa: BLE001
        return _err(base, exc)
    return {
        "match_mode": match_mode,
        "matches": [{
            "business_name": r.get("b1_business_name"), "dba": r.get("dba"),
            "description": r.get("busdesc"), "naics": r.get("naics"),
            "address": r.get("b1_full_address") or r.get("b1_address1"),
            "employees": r.get("employee_num"),
        } for r in rows],
        "match_count": len(rows),
        "note": "The Business Licenses dataset has no status/expiry field; a listing is a registration record, not proof of a currently valid license.",
        "source": base,
    }


_VIOLATION_FIELDS = [
    ("improper_handling", "major_violation_improper", "minor_violation_improper"),
    ("inadequate_facilities", "major_violation_inadequate", "minor_violation_inadequate"),
    ("personal_hygiene", "major_violation_personal", "minor_violation_personal"),
    ("contaminated_food", "major_violation_contaminated", "minor_violation_contaminated"),
    ("unsafe_food_source", "major_violation_unsafe_food", "minor_violation_unsafe_food"),
]


@mcp.tool()
def get_restaurant_inspection(name: str, address: str = "") -> dict:
    """Latest city health inspection for a Berkeley food facility, by name.

    Returns the most recent inspection date and major/minor violation counts.
    The dataset holds only the latest inspection per facility (no history),
    and the city notes some records may be missing during a data-system upgrade.
    """
    if not name.strip():
        return {"error": "name must not be empty"}
    where = sources._like("doing_business_as", name)
    if address:
        where += " AND " + sources._like("restaurant_address", address)
    base = f"https://{JURISDICTION['socrata_domain']}/resource/{JURISDICTION['datasets']['restaurant_inspections']}.json"
    try:
        rows = sources.soda("restaurant_inspections", {"$where": where, "$limit": 25})
    except Exception as exc:  # noqa: BLE001
        return _err(base, exc)
    out = []
    for r in rows:
        cats = {}
        major = minor = 0.0
        for label, maj_f, min_f in _VIOLATION_FIELDS:
            mj, mn = sources._num(r.get(maj_f)), sources._num(r.get(min_f))
            cats[label] = {"major": int(mj), "minor": int(mn)}
            major += mj
            minor += mn
        out.append({
            "name": r.get("doing_business_as"), "address": r.get("restaurant_address"),
            "last_inspection_date": r.get("inspection_date"),
            "major_violations_total": int(major), "minor_violations_total": int(minor),
            "violations_by_category": cats,
        })
    return {
        "matches": out, "match_count": len(out),
        "note": "Only the most recent inspection per facility is published; no inspection history is available in this dataset.",
        "source": base,
    }


@mcp.tool()
def get_budget_lines(fiscal_year: int = 0, department: str = "", fund: str = "",
                     search: str = "", limit: int = 20) -> dict:
    """Query Berkeley's Operating Budget dataset (Socrata) by year/department/fund.

    IMPORTANT: this dataset was last updated in 2016 and covers fiscal years
    2012-2015 only. For the current adopted budget, use the budget books (PDF)
    linked in every result.
    """
    limit = max(1, min(limit, 100))
    coverage = ("Dataset coverage: FY2012-FY2015 only (last updated 2016). "
                "For the current adopted budget, see the budget books at "
                + JURISDICTION["budget_books_url"])
    base = f"https://{JURISDICTION['socrata_domain']}/resource/{JURISDICTION['datasets']['operating_budget']}.json"
    if fiscal_year and not (2012 <= fiscal_year <= 2015):
        return {"coverage": coverage, "lines": [],
                "note": f"No data for FY{fiscal_year}: the machine-readable dataset ends at FY2015.",
                "source": base}
    where = []
    if fiscal_year:
        where.append(f"fiscal_year = {int(fiscal_year)}")
    if department:
        where.append(sources._like("department", department))
    if fund:
        where.append(sources._like("fund", fund))
    if search:
        where.append(f"({sources._like('program', search)}) OR "
                     f"({sources._like('service', search)}) OR "
                     f"({sources._like('description', search)})")
    params: dict = {"$limit": limit, "$order": "fiscal_year DESC, department"}
    if where:
        params["$where"] = " AND ".join(where)
    try:
        rows = sources.soda("operating_budget", params)
        total_params = {"$select": "sum(approved_amount) as total, count(*) as n"}
        if where:
            total_params["$where"] = params["$where"]
        totals = sources.soda("operating_budget", total_params)
    except Exception as exc:  # noqa: BLE001
        return _err(base, exc)
    return {
        "coverage": coverage,
        "line_count_for_filter": int(totals[0]["n"]) if totals else 0,
        "total_approved_for_filter": float(totals[0]["total"]) if totals and totals[0].get("total") else 0,
        "lines": [{
            "fiscal_year": r.get("fiscal_year"), "department": r.get("department"),
            "program": r.get("program"), "service": r.get("service"),
            "fund": r.get("fund"), "expense_category": r.get("expense_category"),
            "recommended_amount": r.get("recommended_amount"),
            "approved_amount": r.get("approved_amount"),
        } for r in rows],
        "source": base,
    }


# ---------------------------------------------------------------------------
# Tool 5 — campaign finance pointer
# ---------------------------------------------------------------------------
@mcp.tool()
def campaign_finance(topic: str = "") -> dict:
    """Where Berkeley campaign finance records live, with live-checked links.

    topic: optional emphasis — "filings", "matching", "contributions", "form700".
    Committee totals (Form 460) are inside the NetFile portal, a JavaScript
    application with no public API; this tool returns the authoritative links
    and explains what each contains rather than pretending to read NetFile.
    """
    links, live = sources.campaign_finance_links()
    return {
        "links": links,
        "links_live_verified_this_call": live,
        "note": ("Berkeley committees file with the City Clerk through NetFile. "
                 "Totals raised/spent per committee are on the Form 460 inside "
                 "NetFile; the Clerk's page publishes the $50+ contributions list "
                 "and the Public Financing Matching Funds Report as PDFs."),
        "source": JURISDICTION["campaign_finance_url"],
    }


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
