from contextlib import asynccontextmanager
from datetime import datetime, timezone
import asyncio
import logging
from pathlib import Path
import re
from time import perf_counter

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import export as exporter
from .business_details import authorized_import_matches, authorized_saved_import_filter, exportable_business_details
from .auth import (
    authenticate,
    check_login_limit,
    clear_failed_logins,
    clear_session_cookie,
    create_session_token,
    record_failed_login,
    require_user,
    set_session_cookie,
)
from .config import get_settings
from .crm import actor, bookmark_place, lead_manager_access, router as crm_router, sales_access
from .communications import router as communications_router
from .account import router as account_router
from .whatsapp import router as whatsapp_router
from .automation import router as automation_router
from .autopilot import router as autopilot_router
from .bulk import router as bulk_router
from .crm_import import router as crm_import_router
from .crm_workspace import router as crm_workspace_router
from .overture import router as overture_router
from .db import SessionLocal, get_db
from .models import Company, ImportedBusiness, Lead
from .places import PlacesClient, PlacesError
from .schemas import BulkDelete, ExportRequest, LeadDetailsRequest, LeadOut, LoginRequest, NotesUpdate, SaveRequest, SearchRequest

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.places = PlacesClient(settings.google_maps_api_key)
    yield
    await app.state.places.aclose()


app = FastAPI(
    title="RDS Lead Finder API",
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_api_docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.enable_api_docs else None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Export-Count", "Server-Timing"],
)


@app.middleware("http")
async def prevent_places_caching(request: Request, call_next):
    started = perf_counter()
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        duration_ms = (perf_counter() - started) * 1000
        prior = response.headers.get("Server-Timing")
        response.headers["Server-Timing"] = f"{prior}, total;dur={duration_ms:.1f}" if prior else f"total;dur={duration_ms:.1f}"
        if request.url.path in {"/api/leads", "/api/leads/details"}:
            logger.info("performance path=%s method=%s status=%s total_ms=%.1f", request.url.path, request.method, response.status_code, duration_ms)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(PlacesError)
async def places_error_handler(_: Request, exc: PlacesError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(_: Request, exc: SQLAlchemyError):
    logger.exception("Database request failed", exc_info=exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database is unavailable. Check DATABASE_URL and run the database migrations."},
    )


def places(request: Request) -> PlacesClient:
    return request.app.state.places


auth_api = APIRouter(prefix="/api/auth")
api = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


@app.get("/health")
def health(db: Session = Depends(get_db)):
    if not settings.auth_configured or not settings.google_maps_api_key:
        raise HTTPException(status_code=503, detail="Service configuration is incomplete.")
    try:
        db.execute(text("SELECT 1"))
        db.execute(text("SELECT 1 FROM crm_pipeline_stages LIMIT 1"))
        db.execute(text("SELECT client_request_id FROM crm_whatsapp_messages LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_discovery_campaigns LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_email_templates LIMIT 1"))
        db.execute(text("SELECT crm_saved FROM crm_companies LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_import_datasets LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_autopilot_campaigns LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_import_jobs LIMIT 1"))
        db.execute(text("SELECT 1 FROM crm_engagements LIMIT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable or CRM migrations are pending.") from exc
    return {"status": "ok"}


@auth_api.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    check_login_limit(request)
    if not authenticate(body.username, body.password, db):
        record_failed_login(request)
        raise HTTPException(status_code=401, detail="Username or password is incorrect.")
    clear_failed_logins(request)
    username = body.username.strip()
    response = JSONResponse({"username": username})
    set_session_cookie(response, create_session_token(username, db))
    return response


@auth_api.get("/me")
def current_user(username: str = Depends(require_user)):
    return {"username": username}


@auth_api.post("/logout")
def logout():
    response = JSONResponse({"signed_out": True})
    clear_session_cookie(response)
    return response


@api.get("/status")
def status(db: Session = Depends(get_db)):
    return {
        "google_key_configured": bool(settings.google_maps_api_key),
        "saved_count": db.scalar(select(func.count(Lead.id))) or 0,
    }


@api.post("/search", dependencies=[Depends(sales_access)])
async def search(body: SearchRequest, user: dict = Depends(actor), client: PlacesClient = Depends(places)):
    result = await client.search(**body.model_dump())
    ids = [row["place_id"] for row in result["results"]]
    if ids:
        def find_companies():
            with SessionLocal() as db:
                stmt = select(Company.place_id, Company.id).where(Company.place_id.in_(ids), Company.crm_saved.is_(True))
                if user["role"] == "sales_executive":
                    stmt = stmt.where(Company.assigned_to == user["username"])
                return dict(db.execute(stmt).all())
        company_ids = await run_in_threadpool(find_companies)
        for row in result["results"]:
            row["company_id"] = company_ids.get(row["place_id"])
            row["is_saved_to_crm"] = row["company_id"] is not None
    return result


# ---- saved leads ---------------------------------------------------------------

@api.get("/leads/ids", dependencies=[Depends(sales_access)])
def saved_ids(user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Lead.place_id).outerjoin(Company, Lead.company_id == Company.id)
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    return {"place_ids": list(db.scalars(stmt))}


@api.post("/leads", dependencies=[Depends(sales_access)])
def save_leads(body: SaveRequest, user: dict = Depends(actor), db: Session = Depends(get_db)):
    wanted = list(dict.fromkeys(p.strip() for p in body.place_ids if p.strip()))
    for attempt in range(2):
        try:
            records = []
            added = 0
            for pid in wanted:
                lead, company, created = bookmark_place(db, pid, user)
                added += int(created)
                records.append({"place_id": pid, "lead_id": lead.id, "company_id": company.id if company else None,
                                "contact_id": lead.contact_id, "is_saved_to_crm": bool(company)})
            db.commit()
            return {"added": added, "skipped": len(wanted) - added, "records": records}
        except IntegrityError:
            db.rollback()
            if attempt:
                raise


@api.get("/leads", dependencies=[Depends(sales_access)])
def list_leads(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(actor),
    db: Session = Depends(get_db),
):
    """Fast, CRM-owned first pass. Live Google fields are requested explicitly."""
    started = perf_counter()
    stmt = select(Lead).outerjoin(Company, Lead.company_id == Company.id)
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    if q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Lead.notes.ilike(needle), Company.name.ilike(needle),
                              Company.email.ilike(needle), Company.city.ilike(needle),
                              Company.tags.ilike(needle), Lead.place_id.ilike(needle),
                              authorized_saved_import_filter(ImportedBusiness.name.ilike(needle),
                                                             ImportedBusiness.phone.ilike(needle),
                                                             ImportedBusiness.city.ilike(needle))))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.with_only_columns(Lead, Company)
        .order_by(Lead.created_at.desc(), Lead.id.desc()).offset(offset).limit(limit)
    ).all()
    imported_by_company, imported_by_place = authorized_import_matches(
        db, {company.id for _, company in rows if company and company.crm_saved},
        {lead.place_id for lead, _ in rows},
    )
    items = []
    for row, company in rows:
        item = LeadOut.model_validate(row).model_dump(mode="json")
        linked = company if company and company.crm_saved else None
        imported = (imported_by_company.get(linked.id) if linked else None) or imported_by_place.get(row.place_id)
        resolved = exportable_business_details(linked, *(imported or (None, None)))
        item["authorized_details"] = {key: detail["value"] for key, detail in resolved.items()}
        item["authorized_sources"] = {key: detail["source"] for key, detail in resolved.items() if detail["source"]}
        item["company_id"] = row.company_id if linked else None
        item["is_saved_to_crm"] = item["company_id"] is not None
        item["company_name"] = resolved["name"]["value"] or ""
        items.append(item)
    logger.info("saved_leads_page db_ms=%.1f total=%s returned=%s", (perf_counter() - started) * 1000, total, len(items))
    return {"total": total, "items": items}


@api.post("/leads/details", dependencies=[Depends(sales_access)])
async def lead_details(body: LeadDetailsRequest, user: dict = Depends(actor), client: PlacesClient = Depends(places)):
    """One bounded, authorized batch of live Places details; never persisted."""
    wanted = list(dict.fromkeys(body.lead_ids))

    def visible_rows():
        with SessionLocal() as db:
            stmt = select(Lead.id, Lead.place_id).outerjoin(Company, Lead.company_id == Company.id).where(Lead.id.in_(wanted))
            if user["role"] == "sales_executive":
                stmt = stmt.where(Company.assigned_to == user["username"])
            return dict(db.execute(stmt).all())

    lookup = await run_in_threadpool(visible_rows)
    if len(lookup) != len(wanted):
        raise HTTPException(404, "One or more saved leads were not found.")
    started = perf_counter()
    details = await asyncio.gather(*(client.details(lookup[lead_id]) for lead_id in wanted), return_exceptions=True)
    items = []
    failed = 0
    for lead_id, detail in zip(wanted, details):
        if isinstance(detail, PlacesError):
            failed += 1
            items.append({"id": lead_id, "requested_place_id": lookup[lead_id], "place": None,
                          "stale": False, "error": detail.message, "error_status": detail.status})
            continue
        if isinstance(detail, Exception):
            logger.exception("Unexpected Places detail failure for saved lead", exc_info=detail)
            failed += 1
            items.append({"id": lead_id, "requested_place_id": lookup[lead_id], "place": None,
                          "stale": False, "error": "Could not load details from Google.", "error_status": 502})
            continue
        items.append({"id": lead_id, "requested_place_id": lookup[lead_id],
                      "place": detail, "stale": detail is None, "error": ""})
    logger.info("saved_leads_details places_ms=%.1f count=%s failed=%s", (perf_counter() - started) * 1000, len(items), failed)
    return {"items": items}


@api.patch("/leads/{lead_id}", dependencies=[Depends(sales_access)])
def update_notes(lead_id: int, body: NotesUpdate, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found.")
    lead.notes = body.notes
    db.commit()
    return LeadOut.model_validate(lead)


@api.delete("/leads/{lead_id}", dependencies=[Depends(lead_manager_access)])
def delete_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found.")
    db.delete(lead)
    db.commit()
    return {"deleted": 1}


@api.post("/leads/bulk-delete", dependencies=[Depends(lead_manager_access)])
def bulk_delete(body: BulkDelete, db: Session = Depends(get_db)):
    leads = db.scalars(select(Lead).where(Lead.id.in_(body.ids))).all()
    for lead in leads:
        db.delete(lead)
    db.commit()
    return {"deleted": len(leads)}


# ---- export --------------------------------------------------------------------

@api.post("/export", dependencies=[Depends(sales_access)])
def export(body: ExportRequest, user: dict = Depends(actor), db: Session = Depends(get_db)):
    required = {
        "results": body.place_ids, "selected": body.place_ids,
        "saved_selected": body.lead_ids, "companies_selected": body.company_ids,
        "contacts_selected": body.contact_ids, "bulk_selected": body.business_ids,
    }
    if body.scope in required and not required[body.scope]:
        raise HTTPException(400, "Select records or run a search before exporting.")
    try:
        data = exporter.collect_rows(
            db, scope=body.scope, user=user, place_ids=body.place_ids, lead_ids=body.lead_ids,
            company_ids=body.company_ids, contact_ids=body.contact_ids, q=body.q,
            campaign_id=body.campaign_id, business_ids=body.business_ids, website_status=body.website_status,
            category=body.category, city=body.city, sales_status=body.sales_status,
        )
    except ValueError as exc:
        raise HTTPException(413, str(exc)) from exc
    if not data:
        raise HTTPException(400, "No matching CRM records to export.")
    if body.format == "csv":
        content, media, ext = exporter.to_csv(data), "text/csv; charset=utf-8", "csv"
    else:
        content = exporter.to_xlsx(data)
        media, ext = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    label = body.label or body.scope.replace("_", " ")
    safe_label = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_")[:60] or "Export"
    day = datetime.now(timezone.utc).date().isoformat()
    return Response(
        content,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="RDS_Leads_{safe_label}_{day}.{ext}"',
            "X-Export-Count": str(len(data)),
        },
    )


@api.post("/export/preview", dependencies=[Depends(sales_access)])
def export_preview(body: ExportRequest, user: dict = Depends(actor), db: Session = Depends(get_db)):
    try:
        rows = exporter.collect_rows(
            db, scope=body.scope, user=user, place_ids=body.place_ids, lead_ids=body.lead_ids,
            company_ids=body.company_ids, contact_ids=body.contact_ids, q=body.q,
            campaign_id=body.campaign_id, business_ids=body.business_ids, website_status=body.website_status,
            category=body.category, city=body.city, sales_status=body.sales_status,
        )
    except ValueError as exc:
        raise HTTPException(413, str(exc)) from exc
    return exporter.preview(rows)


app.include_router(auth_api)
app.include_router(api)
app.include_router(bulk_router)
app.include_router(overture_router)
app.include_router(crm_router)
app.include_router(crm_workspace_router)
app.include_router(crm_import_router)
app.include_router(communications_router)
app.include_router(account_router)
app.include_router(whatsapp_router)
app.include_router(automation_router)
app.include_router(autopilot_router)


# In production the Docker image includes the Vite build and FastAPI serves it
# from the same origin as the API, keeping the session cookie first-party.
frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if frontend_dist.is_dir():
    assets_dir = frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found.")
        requested = (frontend_dist / path).resolve()
        if requested.is_relative_to(frontend_dist) and requested.is_file():
            return FileResponse(requested)
        return FileResponse(frontend_dist / "index.html", headers={"Cache-Control": "no-cache"})
