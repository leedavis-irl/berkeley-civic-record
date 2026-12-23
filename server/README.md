---
title: Berkeley Civic Record
emoji: 🏛️
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# Berkeley Civic Record — MCP server

A read-only MCP (Model Context Protocol) server over public City of Berkeley
records: council meetings and agendas, recorded votes parsed from annotated
agendas, 311 cases, business licenses, restaurant inspections, budget lines,
and campaign-finance links. Built for the Muse Connector Platform; see the
repo root for `PRD.md`, `DESIGN.md`, `VERIFICATION.md`, and `SUBMISSION.md`.

Independent community project. **Not affiliated with or endorsed by the City
of Berkeley.** All data is from the city's own public sources
(berkeleyca.gov and data.cityofberkeley.info).

## Tools

| Tool | What it does |
|---|---|
| `upcoming_meetings` | Council meetings with agenda, packet, annotated-agenda, and video links |
| `agenda_search` | Full-text search across recent eAgendas and annotated agendas |
| `vote_lookup` | Recorded votes (mover/seconder, Ayes/Noes/Abstain/Absent) parsed from annotated-agenda PDFs, with per-member tallies |
| `get_311_cases` | 311 case counts, category/status breakdowns, recent cases (Socrata) |
| `lookup_business_license` | Business license records by name |
| `get_restaurant_inspection` | Latest health inspection + violation counts by facility name |
| `get_budget_lines` | Operating Budget dataset lines (FY2012–FY2015 only — disclosed in every result) |
| `campaign_finance` | Live-checked links to NetFile filings and the Clerk's campaign-finance publications |

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
PORT=7860 .venv/bin/python app.py        # serves on http://localhost:7860/mcp
```

Smoke test (with the server running):

```bash
.venv/bin/python test_client.py http://localhost:7860 list
.venv/bin/python test_client.py http://localhost:7860 vote_lookup '{"member": "Humbert", "meeting_date": "2026-12-01"}'
.venv/bin/python test_client.py http://localhost:7860 get_311_cases '{"street": "Oxford"}'
.venv/bin/python test_client.py http://localhost:7860 get_restaurant_inspection '{"name": "Chez Panisse"}'
```

Stop it with Ctrl-C (or kill the process). Downloaded PDFs and parsed votes
are cached under `$CACHE_DIR` (default `/tmp/civic-connector-cache`); delete
that directory to force a full refresh. An optional Socrata app token can be
supplied as `SOCRATA_APP_TOKEN` (not required — public reads are
unauthenticated).

## Deploy to Hugging Face Spaces (free tier) — Lee's steps, not yet done

1. Create a Hugging Face account (Lee does this herself).
2. New Space → name it (e.g. `berkeley-civic-record`) → **SDK: Docker** →
   hardware: **CPU basic (free)** → Create.
3. Push the contents of this `server/` folder to the Space's git repo
   (`app.py`, `sources.py`, `requirements.txt`, `Dockerfile`, and this
   `README.md` — its YAML frontmatter above is the Space config:
   `sdk: docker`, `app_port: 7860`). Alternatively connect the Space to the
   GitHub repo and point it at this folder's contents.
4. Wait for the build; open the Space URL and confirm `GET /` returns the
   status line. The MCP endpoint is `https://<hf-user>-<space-name>.hf.space/mcp`.
5. Run `test_client.py` against that public URL to verify all tools cold.
6. (Optional, free) Enable the keep-warm GitHub Actions ping described in
   `../DESIGN.md` so the Space doesn't idle-sleep before a review.

**Free-tier behavior to expect:** the Space sleeps after ~48 hours without
traffic and takes on the order of a minute to wake on the next request. The
server itself is stateless and cold-start-correct — the first call after a
wake returns the right answer, just slower (it may need to download and parse
an agenda PDF on that call; measured locally: ~2 s for a cold-cache vote
lookup, ~0.03 s warm).

## Configuration

| Env var | Default | Purpose |
|---|---|---|
| `PORT` | `7860` | Listen port (HF Spaces sets this via `app_port`) |
| `CACHE_DIR` | `/tmp/civic-connector-cache` | Where public PDFs/text/vote JSON are cached |
| `SOCRATA_APP_TOKEN` | unset | Optional Socrata app token (raises throttle limits) |
