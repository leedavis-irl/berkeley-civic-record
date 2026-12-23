# Berkeley Civic Record

An MCP connector that lets Muse answer questions about Berkeley city
government from the City of Berkeley's own public records — council meetings,
agendas, recorded votes, 311 cases, restaurant inspections, business licenses,
budget lines, and campaign finance filings.

- **Live MCP endpoint:** https://berkeley-civic-record-production.up.railway.app/mcp
- **Website:** https://leedavis-irl.github.io/berkeley-civic-record/
- **Privacy policy:** https://leedavis-irl.github.io/berkeley-civic-record/privacy.html
- **Terms:** https://leedavis-irl.github.io/berkeley-civic-record/terms.html
- **Full documentation:** [DOCUMENTATION.md](DOCUMENTATION.md)
- **Server code:** [`server/`](server/)

The connector is read-only and unauthenticated. It collects, stores, and sells
no user data — every answer comes from public City of Berkeley sources,
fetched at query time.

Built and maintained by Lee Davis, a Berkeley resident, as a public civic
record project.

## Example questions

- When is the next Berkeley City Council meeting, and what's on the agenda?
- How did Councilmember Tregub vote on the Corridors Zoning items?
- How many times did Councilmember Humbert vote No on December 1?
- How many 311 cases were opened on Oxford Street this year?
- When was Chez Panisse last inspected, and how many major violations did it have?
- What has the council discussed about the Housing Trust Fund?
- Where do I find how much a Berkeley council candidate raised?
- Is there a licensed business at 2100 Shattuck Avenue?
