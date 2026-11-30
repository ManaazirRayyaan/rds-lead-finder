# RDS CRM performance update (30 November 2026)

The saved-leads list now returns a CRM-owned page without waiting for Google Places. The browser loads live details for at most 10 records automatically, then offers an explicit **Load remaining live details** action. Each details request is limited to 10 authorized saved-lead IDs; the shared Places client limits concurrent calls to 8. Google listing fields remain transient and are never copied into the CRM database or a persistent cache. The Contacts page follows the same pattern for linked prospects.

The CRM page now requests only the endpoints its active section needs. Account settings request only the active section's data. Auth metadata and dashboard status/IDs load in parallel. Non-initial routes are lazy-loaded, reducing the first JavaScript chunk from 394.84 kB (118.78 kB gzip) to 260.25 kB (87.40 kB gzip). This is a 26.4% reduction in compressed initial JavaScript; opening a route downloads its own chunk once.

## Controlled endpoint comparison

Measured with FastAPI `TestClient` and a fake Google transport that waits 80 ms for every details call. SQLite was used for both runs. Each dataset was queried five times at `limit=25`; the figures are median first-response duration in milliseconds. These are local, in-process comparisons, not production network or Core Web Vitals measurements.

| Saved leads in database | Before: blocking live details | After: CRM-first page | Automatic Places calls before first response |
| ---: | ---: | ---: | ---: |
| 0 | 1.7 | 2.0 | 0 → 0 |
| 10 | 169.9 | 1.9 | 10 → 0 |
| 25 | 338.2 | 2.0 | 25 → 0 |
| 100 | 340.5 | 1.9 | 25 → 0 |
| 500 | 341.8 | 2.2 | 25 → 0 |
| 1,000 | 341.0 | 2.2 | 25 → 0 |

The first explicit 10-detail batch took 166.4 ms under the same simulated latency. Up to 10 Places calls follow the initial response automatically; additional batches require the user's action. The default page size remains 25 and the API caps a page at 100, so the 500/1,000-row tests exercise pagination rather than rendering the full dataset.

## Observability and remaining limits

- `/api/*` responses include `Server-Timing: total;dur=…`. Saved-leads list and details endpoints log path, status, total duration, database page duration, Places duration, and item counts without logging Place IDs or credentials.
- Production Vercel p95 metrics could not be queried because the team lacks Observability Plus. Neon's `pg_stat_statements` extension is not installed; it was not enabled without approval. A read-only scan check showed sequential scans on small tables, which is not evidence that an index is needed. No schema or database settings were changed.
- No real 3G/4G throttling or production authenticated browser timing was captured. The 80 ms fake upstream test isolates the former blocking request; actual Google latency and mobile network speed will vary.
- The first cold Python function invocation and Neon resume may still add latency. Review Vercel function logs and the new timings after deployment, then choose any further database or instance changes from measured production evidence.

## Verification and rollback

Run `python3 -m pytest -q` in `backend`, and `npm run lint && npm test && npm run build` in `frontend`. A separate local browser pass verified the saved-leads page, explicit remaining-details action, filtered ratings/reviews/phone/address, and progressive Contacts loading using synthetic data. To roll back, use the previous Vercel production deployments for both projects together; the frontend also tolerates the preceding backend list response during rollout.
