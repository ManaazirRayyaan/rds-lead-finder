# RDS CRM

An incremental CRM upgrade of the existing RDS Lead Finder for Rayyaan Digital Studio. The Google Maps lead finder remains intact. Company/contact records, saved-lead linking, editable outreach drafts, Gmail send-only OAuth, account and business settings, WhatsApp Cloud API/webhooks, and budgeted discovery campaigns are implemented in stages. Bulk Lead Discovery now uses a real Overture Places release by default, with licensed CSV/XLSX import as a separate secondary path. See [integration setup](INTEGRATION_SETUP.md) before deploying. Gmail/WhatsApp integrations and the full requested automation suite still require separate account configuration and are not all production-verified.

The app remains private behind signed HTTP-only session cookies. The environment-configured admin is the owner and can add team users with server-enforced roles.

- **Frontend:** React 18, Vite, Tailwind CSS, Lucide (`frontend/`)
- **Backend:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (`backend/`)
- **Google:** Places API (New), Text Search for discovery, Place Details for saved leads

## How it handles Google's terms

Google's Places policies let you store a **Place ID** indefinitely, but prohibit storing or caching other Places content unless a specific exception applies. Google Maps Platform's terms also bar exporting or scraping Maps content for use outside its services, and list copying and saving business names and addresses as an example. So this app is built the compliance-first way:

| What | Where it lives |
|---|---|
| Place ID, your notes, timestamps, CRM relationship IDs | PostgreSQL `leads` table |
| Name, phone, website, rating, review count, address | Fetched live from Google when shown and not cached or written to the database |
| Exports (CSV / Excel) | Overture-discovered and independently licensed imported/CRM fields when present, plus Place ID and generated Maps link for Google-only leads. Live Google listing fields are not exported. |
| CRM companies and contacts | RDS-entered or independently sourced information in separate CRM tables; Place ID may link a prospect without copying Google fields |

Results are shown with Google Maps attribution, and the app includes Terms and Privacy pages. Review those pages, add the deployment operator's contact details, and re-read the [Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies) and [Maps Platform Terms of Service](https://cloud.google.com/maps-platform/terms) before public deployment or volume outreach.

## Cost notes

- A search uses **Text Search (New)** with a field mask for the displayed lead fields. Phone, website, rating and review count are Enterprise-tier fields, so those searches bill at the Enterprise rate. Check current rates on Google's pricing page.
- Each search fetches up to 3 pages of 20 results. Google caps a query at roughly 60 results, so split large cities by locality or category.
- Opening or refreshing **Saved leads** makes one Place Details call per lead on the page (25 by default). Use the 25 per page default and set a budget alert in Google Cloud.

## Advanced lead search

Lead Finder supports country/state text, city/locality, category/keyword and radius, plus website availability, minimum/maximum Google user-rating counts, minimum/maximum star ratings, and business status. The frontend loads one Google Text Search page per click, up to three pages per query; it shows distinct candidates examined and qualifying matches. Filtering is applied to the returned candidate set, **not all businesses in an area**. See [Google's Text Search limit](https://developers.google.com/maps/documentation/places/web-service/text-search).

The default business-status rule accepts only `OPERATIONAL`. “Include Temporarily Closed” accepts `OPERATIONAL` and `CLOSED_TEMPORARILY`; “All Except Permanently Closed” also includes unknown and future-opening statuses. `CLOSED_PERMANENTLY` is always excluded from normal search. An unknown status is never silently treated as operational. Missing rating/count values fail an active numeric filter, including a maximum of zero. “No Website Reported” means `websiteUri` was omitted from a successful response whose field mask requested it; it is not proof the business has no website. A present but invalid website value is classified as unknown and excluded from website-specific filters.

The existing search already requested `websiteUri`, `rating`, and `userRatingCount`. This change adds `businessStatus` to Text Search and Place Details field masks. No Place Details calls are added during filtering. Google documents `businessStatus` as Pro and the existing website/rating/count fields as Enterprise, so the requested search fields remain in the Text Search Enterprise SKU; **each page is still a separate billable request**. A radius search additionally performs one location-centering Text Search request, then reuses that center for later pages. Check [current Google SKU details](https://developers.google.com/maps/billing-and-pricing/sku-details/places) and your account's pricing before volume searches. `userRatingCount` is Google's count of user ratings, not necessarily written review text.

## Bulk discovery without a file upload

Open **Bulk Lead Discovery → Discover Businesses** (the default tab). Select a country, state, district or city scope, category, target maximum (1–5,000), and geographic tile budget, then approve the estimated processing usage. The backend resolves a [geoBoundaries](https://www.geoboundaries.org/) polygon, selects files from the current [Overture Places STAC release](https://stac.overturemaps.org/catalog.json), scans matching GeoParquet rows with Apache Arrow, checks actual coordinates against the polygon, de-duplicates Overture IDs, and saves one database checkpoint per [Vercel Queue](https://vercel.com/docs/queues) delivery. No global dataset is copied into the function, and the browser can close after starting the campaign. Pause, resume, retry and cancel are supported. The CSV/XLSX import remains under **Import Existing Dataset**.

The target is a ceiling, not a coverage guarantee. A tile budget below the number of intersecting tiles searches only part of the area. Country and state scopes use polygon boundaries even if source addresses are incomplete; city scope uses the source locality text within the state boundary and can miss records with no locality. Missing websites mean **not listed in Overture**, not proof the business has none. Overture currently supplies no ratings or review counts, so those filters and export values are unavailable. Business status is included only when the source provides it. Source release, record provenance, and boundary attribution are retained. Overture data access has no provider API fee, but Vercel functions, queues, network transfer and database usage can be metered; no always-on worker is provisioned.

Bulk results have server-side search, sort, website filter and pagination. Selected or all filtered results can be exported as CSV/XLSX with actual available names, phones, email, websites, addresses, location, category and status. **Save to CRM** reuses or creates a company, retains provenance and creates a business contact without assuming messaging consent. Overture Places data is published under [CDLA Permissive 2.0 / Apache 2.0 / CC0 terms](https://docs.overturemaps.org/guides/places/); boundary licenses vary by geography and are shown at estimate time.

## Setup

### 1. Google Cloud
1. Create a project and enable billing.
2. Enable **Places API (New)**.
3. Create an API key and restrict it to *Places API (New)* only. Keep it on the backend; the frontend never sees it.
4. Add a budget alert.

### 2. Backend
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate    # Windows: py -m venv .venv && .venv\Scripts\activate
python -m pip install -r requirements.txt
cp .env.example .env                                   # fill in the values
python scripts/generate_auth_config.py --write-env      # choose the local login password and update .env
createdb rds_lead_finder                               # or use any PostgreSQL URL in DATABASE_URL
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
Run the tests (they use a temporary SQLite file and a fake Google transport, no key needed): `python -m pytest`. To additionally verify a real current Overture release end to end, run `OVERTURE_LIVE=1 python -m pytest -k overture_live` from `backend/` with network access.

Saved Leads and Companies load a paginated CRM page first, then resolve live Google listing details for every visible Place-ID row in batches of at most 10, up to the 100-row visible-page budget. Failed lookups can be retried without deleting the saved lead. Independently sourced, explicitly linked business fields appear immediately and can be exported when the dataset grants storage and export rights; live Google fields remain display-only. The export review shows how many selected rows have exportable names, phones, websites, and addresses before downloading. See [PERFORMANCE.md](PERFORMANCE.md) for measurements, limits, and rollout notes.

### 3. Frontend
```bash
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to localhost:8000
```

## Deploy

The live installation uses the separate Vercel projects described below. A legacy Render Blueprint can still serve the combined app, but Overture bulk jobs require the Vercel Queue subscriber or an equivalent durable worker and will not run unattended on that Blueprint alone.

### Legacy Render alternative (without Overture queue processing)

1. Run `python3 backend/scripts/generate_auth_config.py`. Keep the password you chose and copy the generated `ADMIN_PASSWORD_HASH` output. Render needs the complete value beginning with `$argon2id$`, not your plain-text password.
2. Create a **private** empty GitHub repository, then push this folder. The included `.gitignore` keeps `backend/.env` and other local secrets out of Git:
   ```bash
   git init
   git add .
   git commit -m "Prepare private deployment"
   git branch -M main
   git remote add origin https://github.com/ManaazirRayyaan/RDS-leads-.git
   git push -u origin main
   ```
3. In Render, choose **New → Blueprint**, connect the repository, and select its root `render.yaml`.
4. When Render asks for secret values, set `GOOGLE_MAPS_API_KEY` and paste the complete generated hash into `ADMIN_PASSWORD_HASH` without quotes. If you change it later, save the environment change and restart/redeploy the service.
5. Deploy the Blueprint. Render generates the session-signing secret, creates PostgreSQL, runs migrations, and provides the single app URL.
6. Open that URL and sign in with username `admin` and the password you chose.

`AUTH_COOKIE_SECURE=true` and API docs are disabled by the production Blueprint. To change the username, edit `ADMIN_USERNAME` in `render.yaml` before deploying.

The supplied Blueprint uses Render's free web service and free Postgres plan for evaluation. Free Postgres expires after 30 days and has no backups; Render currently provides a 14-day grace period to upgrade before deletion. For permanent use, change the database plan from `free` to `256mb` in `render.yaml` before deploying, or upgrade it before the trial database expires.

### Current Vercel backend and frontend

The live deployment uses separate Vercel projects: backend (`backend/`) and frontend (`frontend/`). The included `index.py` is the backend serverless entrypoint and `.python-version` selects Python 3.13. Add these backend project environment variables before deploying:

- `DATABASE_URL`: the external/pooled PostgreSQL connection string supplied by your database provider. A local socket URL does not work on Vercel.
- `GOOGLE_MAPS_API_KEY`
- `ADMIN_USERNAME` (normally `admin`)
- `ADMIN_PASSWORD_HASH`
- `SESSION_SECRET` (at least 32 random characters)
- `AUTH_COOKIE_SECURE=true`
- `ENABLE_API_DOCS=false`
- `CORS_ORIGINS`: the exact frontend URL, such as `https://your-frontend.vercel.app`

Run `alembic upgrade head` using a **direct, non-pooled** PostgreSQL connection before deploying new CRM routes. Revision `0013` adds Overture source, provenance and tile-checkpoint columns without deleting CRM records. Test migrations on a staging branch before rollout. Vercel automatically registers the Python Queue subscriber in `backend/app/bulk_worker.py`; there is no continuously running daemon. For the supplied separate frontend project, `frontend/vercel.json` proxies `/api/*` to the production backend so authentication remains same-origin. Update that rewrite destination if the backend project domain changes. Set `PUBLIC_BASE_URL` to the frontend's browser-facing origin for Gmail OAuth and Meta webhook URL; see the [integration guide](INTEGRATION_SETUP.md).

Bookmarking a Maps lead saves its Place ID without creating a CRM company. **Save to CRM** explicitly creates or reuses the canonical company keyed by Place ID; `/api/crm/places/status` reports the persistent conversion state. Maps listing details appear in a field-by-field, read-only live layer and are not stored. The editable CRM layer accepts independently sourced details with provenance, including Overture-discovered details. If an independently obtained email or phone and its source/permission basis are entered on the company, the CRM creates or reuses one linked business contact with an empty person name. Opening a contact or company prepares editable email and WhatsApp drafts; nothing is sent automatically. Outbound drafts use an independently sourced CRM business name, never a live Maps listing name. WhatsApp Cloud API sending additionally requires approved Meta templates, complete dated consent evidence, a connected integration, and explicit owner activation; it is disabled by default.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Verify the administrator password and create a session |
| GET | `/api/auth/me` | Check the current signed-in administrator |
| POST | `/api/auth/logout` | Clear the current session |
| POST | `/api/search` | Text Search with pagination, deduped by Place ID |
| POST | `/api/bulk/overture/estimate`, `/api/bulk/overture/campaigns` | Estimate and start a real Overture Places discovery job |
| GET/POST | `/api/bulk/campaigns/*` | Campaign status, result pages, pause/resume/retry/cancel, and CRM save |
| GET | `/api/leads?limit=&offset=&q=` | Saved leads page with live details (`q` searches notes) |
| GET | `/api/leads/ids` | Saved Place IDs |
| POST | `/api/leads` | Bookmark Place IDs without converting them into CRM companies |
| PATCH / DELETE | `/api/leads/{id}` | Edit notes / remove |
| POST | `/api/leads/bulk-delete` | Remove several |
| POST | `/api/export` | `format` csv or xlsx; `scope` results, selected, saved, saved_selected, companies, companies_selected, contacts, or contacts_selected. Selected scopes accept matching IDs; `q` filters saved/CRM scopes. |
| GET/POST/PATCH | `/api/crm/companies`, `/contacts`, `/deals`, `/tasks`, `/stages`, `/users` | CRM foundation with role checks |
| GET | `/api/crm/places/status?place_id=` | Authoritative saved-to-CRM status and company ID |
| POST | `/api/crm/companies/from-place` | Idempotently convert a Place ID to a CRM company |
| GET | `/api/crm/dashboard` | Counts from persisted records |
| GET | `/api/crm/prospects` | Saved CRM businesses with live Places details |
| GET/POST/PATCH/DELETE | `/api/crm/templates` | Persistent email and WhatsApp templates |
| GET/POST | `/api/crm/gmail/*`, `/api/crm/emails*` | Send-only Gmail OAuth and CRM outbound history |
| GET/PATCH/POST/PUT | `/api/crm/settings/*` | Private profile, password, image and business settings |
| GET/POST/PATCH | `/api/crm/whatsapp/*` | Meta configuration, approved-template sending, signed webhook and conversation history |
| GET/POST/PATCH | `/api/crm/automation/*` | Campaigns, scheduled discovery, human prospect review and metrics |

## Known limits
- This is a staged CRM implementation. WhatsApp code is implemented but not connected or verified against a real Meta account. Gmail reply sync, automated outreach scheduling/sending, proposal PDFs/attachments, verified profile-email changes, Calendar, quotations, agreements, projects, invoices, payments, and full cost analytics are not implemented. Scheduled discovery never sends messages.
- Login throttling is held in process memory. A multi-instance production deployment needs a shared rate limiter.
- Saved-lead search, filter and sort apply to the page on screen, because details are fetched per page to control cost.
- Google can retire or change a Place ID. Those leads show "Listing no longer found on Google"; remove them or search again.
- Overture coverage and field completeness vary; there is no review/rating feed. Country searches can be partial if the approved tile budget is too low. City scope depends on source locality text. Overture taxonomy category matches are approximate outside the explicitly mapped dental-clinic category.
