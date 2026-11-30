# RDS CRM implementation plan

Updated 2026-11-27. This is an incremental upgrade of the existing RDS Lead Finder, not a replacement. **The CRM is not production-ready and is not yet the full workflow in the master brief.**

## Existing architecture and preserved behavior

- React 18/Vite/Tailwind frontend; FastAPI/SQLAlchemy/Alembic backend; PostgreSQL in deployment, SQLite for tests. Session authentication uses an Argon2 admin password hash, signed HTTP-only cookie, and the existing login flow.
- Google Places API (New) supplies search and live details. Existing saved leads retain only Place IDs, RDS notes, timestamps, and CRM relationship IDs. Migration `0004` adds nullable company/contact foreign keys and backfills company links without copying Google listing content.
- The existing search, rating/review count, saved-lead list, notes, and compliant ID-only export are preserved. CRM links a Place ID without copying Google listing name, address, phone, website, or rating into RDS-owned records. A user enters company details from a source they are entitled to use.
- One Render Docker service can run migrations and serve the frontend/API together. The split Vercel setup proxies frontend `/api/*` to a Python backend and uses external Postgres. A daily Vercel Cron can trigger up to three bounded, persisted Places discovery runs; no continuous worker or delayed outbound queue exists yet.

## Phase 1 — CRM foundation: implemented locally

| Deliverable | Current state | Acceptance |
|---|---|---|
| Additive schema and seeded pipeline | `0002_crm_foundation.py` | Existing `leads` survive; all 14 stages present |
| Companies/contacts/360 profiles | API + UI for manual companies, Place ID linkage, contacts, profile edits, related records and activity | Create, find, edit, link and reopen a record after reload |
| Deals/pipeline | Persistent deals, drag/drop and select-based stage move, stage customization for owner | Move a deal, reload, and see its stage plus audit event |
| Tasks and notes | Persistent due dates, completion, manual notes, activity events | Add/complete a follow-up and see it in profile/dashboard |
| Team roles | Owner via existing environment credentials; persistent team users with server-side role checks | Sales executive sees assigned companies only; inactive user loses access |
| Dashboard | Real saved prospect, company, contact, open/won/lost deal, weighted value and overdue task counts | Counts change after record mutations; no invented email/finance metrics |
| Advanced lead filters | Website availability, rating-count and star-rating ranges, business status, candidate/match counts, explicit one-page-at-a-time pagination | Combined filters return only verified matches; permanently closed never appears in search; existing save-to-CRM flow remains intact |

Phase 1 still lacks bulk CSV import/export for RDS-owned records, duplicate resolution beyond Place ID and contact-email checks, granular assignment UI, robust audit trails for authentication/configuration changes, and full automated browser tests.

## Phase 2 — account settings and communications: implemented locally, provider verification pending

Implemented: migrations through `0008`, persistent profile picture/name and business settings, secure password change with session revocation, Gmail send-only OAuth/status/self-test, encrypted refresh-token storage, contact/company personalized preview with safe fallbacks, email consent gate, separate WhatsApp opt-in evidence, outbound send/history/activity, hourly send cap, and clearly labeled `wa.me` click-to-chat fallback. Tests use fake providers; **no real Google or Meta account is connected by this code alone**.

Also implemented locally: encrypted Meta configuration, connection test, approved-template-only manual Cloud API submission with idempotency keys, signed/deduplicated webhook, unmatched conversation review, provider status tracking, reply classification correction and human follow-up tasks. Provider sending is disabled until a successful connection test and an explicit owner setting; emergency stop starts engaged. Full country-specific messaging policy validation, document attachments, Gmail inbox sync and real-provider verification remain.

## Phase 2B — sales discovery automation: implemented locally, no automated outreach

Campaigns store target category/location/filter settings, per-run Places page and lead caps, frequency and assignee. They start paused. Manual runs and a daily authenticated Vercel Cron use the same bounded search path, dedupe on Place ID, and write only permitted Place IDs to a review queue. A human can inspect live details, save, approve or dismiss. Review approval never grants messaging consent. Dashboard counts are from database records; monetary API cost is not estimated. There is no automated message sender, proposal PDF generator or delay/retry queue yet.

Acceptance for Phase 2: with verified external credentials, an authorized owner connects Gmail; a consented contact receives a reviewed personalized message; Gmail returns a provider message ID; outbound history appears in the contact profile. A separately approved read-sync design associates only CRM-related replies. With a configured Meta business account, approved templates send only to opted-in contacts, webhook events are signature-checked and deduplicated, and the UI shows provider-confirmed statuses.

## Phase 3 — calendar and sales documents: not started

Add Google Calendar OAuth and availability checks, meeting creation/updates with timezone and invite handling, booking safeguards, quotation line items/versioning/PDF, agreement versions/signature evidence, and private attachment storage. Acceptance: a meeting created for a contact appears in Google Calendar and CRM; a quotation and signed agreement remain attached to the deal with access-controlled downloads.

## Phase 4 — finance and projects: not started

Add projects/milestones, invoices, payment records and reconciliation, reminders and notification worker. Acceptance: marking a deal Won creates/links a project by deliberate user action; invoice totals, payments, and outstanding balance reconcile from persisted transaction records; retries do not duplicate invoices or messages.

## Phase 5 — analytics and production polish: not started

Add reports by date/team/source, role-specific financial permissions, global search, paginated API queries, structured audit logs, rate limiting shared across instances, CSRF review, database backup/restore drills, integration-health monitoring, accessibility/mobile QA, and end-to-end tests on a staging deployment. Acceptance: the full brief's discover→contact→meeting→quote→agreement→project→invoice→payment journey passes on staging with real provider test accounts and recovery procedures tested.

## Immediate deployment prerequisites

1. Back up the production PostgreSQL database. Migrations through `0008` were tested on an isolated Neon branch with 60 existing leads preserved. Run `alembic upgrade head` against a direct production connection only as part of a coordinated release; confirm `alembic_version=0008` and the `leads` count is unchanged.
2. Set `PUBLIC_BASE_URL` to the browser-facing origin (not the private backend URL). Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, generated `INTEGRATION_ENCRYPTION_KEY`, and backend-only `CRON_SECRET` as applicable; see [integration setup](INTEGRATION_SETUP.md).
3. Keep `ADMIN_PASSWORD_HASH`, `SESSION_SECRET`, `DATABASE_URL`, Google keys, and OAuth secrets in backend deployment secrets. Never place them in Vite variables.
4. Verify sign-in, Places search, saved lead listing, CRM CRUD, role restrictions, Gmail OAuth callback/send and Meta webhook/template flow with provider test accounts. Do not enable real outreach until consent and current provider/country policies are confirmed.

## API overview

`/api/crm/companies`, `/api/crm/contacts`, `/api/crm/deals`, `/api/crm/tasks`, `/api/crm/activities`, `/api/crm/dashboard`, `/api/crm/users`, `/api/crm/stages`, `/api/crm/templates`, `/api/crm/settings/*`, `/api/crm/gmail/*`, `/api/crm/emails*`, `/api/crm/whatsapp/*`, and `/api/crm/automation/*`. The Meta webhook and Bearer-protected Cron tick are the only unauthenticated CRM endpoints; all others require a session and role checks.
