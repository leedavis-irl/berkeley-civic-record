# Berkeley Civic Record — Documentation

Berkeley Civic Record is a Model Context Protocol (MCP) server that answers
questions about Berkeley, California city government from the city's own
public records. It is read-only, unauthenticated, and free. It collects no
user data.

- **MCP endpoint:** `https://berkeley-civic-record-production.up.railway.app/mcp`
- **Transport:** MCP streamable HTTP
- **Authentication:** none
- **Hosting:** Railway (free plan). The service sleeps when idle; the first
  request after a quiet period may take up to a minute while it wakes.

## Tools

### `upcoming_meetings`
List Berkeley City Council meetings with agenda, packet, and video links.

| Parameter | Type | Notes |
|---|---|---|
| `limit` | int | Default 5, max 15. |

Returns meetings on/after today first if any are posted; otherwise the most
recent past meetings, with a note that no future meeting is currently posted.

### `agenda_search`
Search recent council eAgendas and annotated agendas for a word or phrase.

| Parameter | Type | Notes |
|---|---|---|
| `query` | string | Word or phrase, case-insensitive. |
| `meetings_back` | int | How many recent meetings to search. Default 8, max 24. |

Returns matching excerpts with meeting context and links.

### `vote_lookup`
Look up recorded City Council votes, parsed from the annotated-agenda PDFs
the city publishes after each meeting.

| Parameter | Type | Notes |
|---|---|---|
| `member` | string | Councilmember last name (e.g. `"Tregub"`). Adds that member's Aye/No/Abstain/Absent tally. |
| `topic` | string | Keywords matched against the motion text (e.g. `"Corridors Zoning"`). |
| `meeting_date` | string | `YYYY-MM-DD` to restrict to a single meeting. |
| `meetings_back` | int | How many recent meetings to parse otherwise. Default 6, max 24. |

### `get_311_cases`
Count and sample Berkeley 311 service-request cases (city Socrata dataset).

| Parameter | Type | Notes |
|---|---|---|
| `street` | string | Street name fragment, e.g. `"Oxford"`. |
| `category` | string | Case type fragment, e.g. `"Trash"`. |
| `since` / `until` | string | `YYYY-MM-DD`. Default: the current calendar year. |
| `limit` | int | Sample size. Default 10, max 50. |

Returns the total count, a per-category breakdown, a status breakdown, and
the most recent matching cases.

### `lookup_business_license`
Find Berkeley business license records by business name or DBA fragment.

Note: the city's dataset publishes no license status or expiry field, so a
result shows a registered business record — it is not proof of a currently
valid license.

### `get_restaurant_inspection`
Latest city health inspection for a Berkeley food facility, by name (optional
`address` to disambiguate). Returns the most recent inspection date and
major/minor violation counts. The dataset holds only the latest inspection
per facility (no history), and the city notes some records may be missing
during a data-system upgrade.

### `get_budget_lines`
Query the city's Operating Budget dataset by fiscal year, department, fund,
or free-text search.

**Important:** this dataset was last updated in 2016 and covers fiscal years
2012–2015 only. Every result links to the city's current budget books (PDF)
for the adopted budget.

### `campaign_finance`
Where Berkeley campaign finance records live, with links verified live at
call time. Optional `topic`: `"filings"`, `"matching"`, `"contributions"`,
or `"form700"`. Committee totals (Form 460) live inside the City Clerk's
NetFile portal, a JavaScript application with no public API; this tool
returns the authoritative links and explains what each contains rather than
pretending to read NetFile.

## Data sources

All data comes from public City of Berkeley sources, fetched at query time:

- City Council agendas index and annotated-agenda PDFs (city website)
- City of Berkeley open data portal (Socrata): 311 cases, business licenses,
  restaurant inspections, operating budget
- City Clerk campaign finance pages and the NetFile portal (linked, not scraped)

## Known limits

- Vote topic filtering is keyword-based against motion text; a topic search
  can miss motions whose wording differs. Member and date filters are exact.
- The 311 dataset updates daily, so counts for the current year drift.
- The operating budget dataset ends at FY2015 (see above).
- Restaurant inspection data holds the latest inspection per facility only.

## Verification

The endpoint was verified against the city's published records on
December 23, 2026, including: Councilmember Tregub's three Corridors Zoning
votes on December 1, 2026 (No / Aye / Aye); Councilmember Humbert's No count
for the December 1, 2026 meeting (2); 311 cases on Oxford Street in 2026;
and Chez Panisse's most recent inspection (October 23, 2026, 0 violations).

## Running your own copy

The server is in [`server/`](server/). It is a Python MCP server
(`mcp>=1.2,<2`, `httpx`, `pypdf`) with a Dockerfile; it reads its port from
the `PORT` environment variable (default 7860) and keeps a disposable cache
under `CACHE_DIR`. The design is jurisdiction-parameterized: the Berkeley
endpoints and dataset IDs live in one configuration block, so another city's
open-data portal can be substituted.

## Privacy

The connector receives only the question being asked. It stores nothing about
users, sets no cookies, and shares nothing with third parties. The cache
holds copies of public city documents only and is disposable. See the
[privacy policy](https://leedavis-irl.github.io/berkeley-civic-record/privacy.html).
