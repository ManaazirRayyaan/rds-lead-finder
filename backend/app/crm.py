"""RDS-owned CRM records. Google Places content is never copied into these tables."""
import asyncio
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import password_hash, require_user
from .business_details import apply_authorized_enrichment, authorized_company_name, authorized_import_matches, independent_source, resolve_business_details
from .config import get_settings
from .db import get_db
from .models import Activity, Company, Contact, CRMTask, CRMUser, Deal, EmailMessage, Engagement, Lead, PipelineStage
from .places import PlacesError

router = APIRouter(prefix="/api/crm", dependencies=[Depends(require_user)])
ROLES = {"owner", "sales_manager", "sales_executive", "project_manager", "finance"}
WRITE_ROLES = {"owner", "sales_manager", "sales_executive"}


def actor(username: str = Depends(require_user), db: Session = Depends(get_db)) -> dict:
    if username == get_settings().admin_username.strip():
        return {"username": username, "role": "owner"}
    user = db.scalar(select(CRMUser).where(CRMUser.username == username, CRMUser.active.is_(True)))
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return {"username": user.username, "role": user.role}


def _allow(user: dict, roles: set[str]) -> None:
    if user["role"] not in roles:
        raise HTTPException(403, "You do not have permission to perform this action.")


def sales_access(user: dict = Depends(actor)) -> None:
    _allow(user, WRITE_ROLES)


def lead_manager_access(user: dict = Depends(actor)) -> None:
    _allow(user, {"owner", "sales_manager"})


def _visible_company(db: Session, company_id: int, user: dict) -> Company:
    company = db.get(Company, company_id)
    if not company or not company.crm_saved or (user["role"] == "sales_executive" and company.assigned_to != user["username"]):
        raise HTTPException(404, "Company not found.")
    return company


def _log(db: Session, user: dict, action: str, detail: str = "", *, company_id=None, contact_id=None, deal_id=None):
    db.add(Activity(actor=user["username"], action=action, detail=detail, company_id=company_id, contact_id=contact_id, deal_id=deal_id))


def _out(row):
    data = {c.key: getattr(row, c.key) for c in row.__table__.columns}
    for key in ("value", "agreed_value"):
        if key in data and isinstance(data[key], Decimal):
            data[key] = float(data[key])
    data.pop("password_hash", None)
    return data


def _business_contact(db: Session, company: Company, user: dict, previous: tuple[str, str] = ("", "")) -> Contact | None:
    """Mirror only RDS-entered company details, never live Google fields."""
    row = db.scalar(select(Contact).where(Contact.company_id == company.id, Contact.contact_type == "business"))
    if not independent_source(company.contact_data_source) or not (company.email.strip() or company.phone.strip()):
        return row
    if row is None:
        if company.email.strip():
            matching = db.scalar(select(Contact).where(func.lower(Contact.email) == company.email.strip().lower()))
            if matching and matching.company_id == company.id:
                for lead in db.scalars(select(Lead).where(Lead.company_id == company.id)):
                    lead.contact_id = matching.id
                return matching
            if matching:
                raise HTTPException(409, "That email is already linked to another CRM contact. Resolve the duplicate before saving.")
        row = Contact(company_id=company.id, contact_type="business", first_name="", email=company.email.strip(), phone=company.phone.strip(), assigned_to=company.assigned_to or user["username"], consent=False)
        db.add(row)
        db.flush()
        _log(db, user, "contact.created", "Business contact from RDS-entered details", company_id=company.id, contact_id=row.id)
    else:
        for field, old in zip(("email", "phone"), previous):
            incoming = getattr(company, field).strip()
            current = getattr(row, field).strip()
            if incoming and (not current or current == old):
                setattr(row, field, incoming)
    for lead in db.scalars(select(Lead).where(Lead.company_id == company.id)):
        lead.contact_id = row.id
    return row


def _check_independent_company_sources(data: dict) -> None:
    """Only independently sourced new profile/metric fields may enter the CRM."""
    profile_fields = (data.get("category"), data.get("website_status"))
    metric_fields = (data.get("rating"), data.get("reviews_count"), data.get("operating_status"))
    for values, source_key in ((profile_fields, "profile_data_source"), (metric_fields, "metrics_data_source")):
        if any(value is not None and value != "" for value in values):
            source = (data.get(source_key) or "").strip()
            if len(source) < 3 or re.search(r"\b(?:google|maps|places api)\b", source, re.IGNORECASE):
                raise HTTPException(422, f"Record an independent, export-permitted {source_key.replace('_', ' ')}.")


def link_saved_place(db: Session, place_id: str, user: dict) -> tuple[Lead, Company, Contact | None, bool]:
    """Explicitly convert a Place ID to CRM, reusing legacy placeholders."""
    company = db.scalar(select(Company).where(Company.place_id == place_id))
    if company is None:
        company = Company(place_id=place_id, source="Google Maps Place ID", assigned_to=user["username"], crm_saved=True)
        db.add(company)
        db.flush()
        _log(db, user, "company.created", "Linked Google Place ID; listing details not copied", company_id=company.id)
    elif not company.crm_saved:
        if user["role"] == "sales_executive" and company.assigned_to not in ("", user["username"]):
            raise HTTPException(404, "Company not found.")
        company.crm_saved = True
        company.assigned_to = company.assigned_to or user["username"]
        _log(db, user, "company.converted", "Saved lead promoted to CRM; listing details not copied", company_id=company.id)
    else:
        _visible_company(db, company.id, user)
    lead = db.scalar(select(Lead).where(Lead.place_id == place_id))
    created = lead is None
    if lead is None:
        lead = Lead(place_id=place_id, notes="")
        db.add(lead)
        db.flush()
    lead.company_id = company.id
    contact = _business_contact(db, company, user)
    if contact is None:
        linked_contacts = db.scalars(select(Contact).where(Contact.company_id == company.id).limit(2)).all()
        contact = linked_contacts[0] if len(linked_contacts) == 1 else None
    lead.contact_id = contact.id if contact else None
    return lead, company, contact, created


def bookmark_place(db: Session, place_id: str, user: dict) -> tuple[Lead, Company | None, bool]:
    """Bookmark a Place ID without creating a CRM company or contact."""
    company = db.scalar(select(Company).where(Company.place_id == place_id))
    if company and company.crm_saved:
        _visible_company(db, company.id, user)
    lead = db.scalar(select(Lead).where(Lead.place_id == place_id))
    created = lead is None
    if lead is None:
        lead = Lead(place_id=place_id, notes="", company_id=company.id if company else None)
        db.add(lead)
        db.flush()
    elif company and lead.company_id is None:
        lead.company_id = company.id
    return lead, company if company and company.crm_saved else None, created


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    website: str = Field(default="", max_length=500)
    industry: str = Field(default="", max_length=150)
    category: str = Field(default="", max_length=150)
    website_status: Literal["", "listed", "not_listed", "unknown"] = ""
    rating: float | None = Field(default=None, ge=0, le=5)
    reviews_count: int | None = Field(default=None, ge=0)
    operating_status: Literal["", "OPERATIONAL", "CLOSED_TEMPORARILY", "CLOSED_PERMANENTLY", "UNKNOWN"] = ""
    metrics_data_source: str = Field(default="", max_length=500)
    email: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=100)
    contact_data_source: str = Field(default="", max_length=500)
    profile_data_source: str = Field(default="", max_length=500)
    country: str = Field(default="", max_length=100)
    state: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=100)
    address: str = Field(default="", max_length=2000)
    source: str = Field(default="manual", max_length=100)
    assigned_to: str = Field(default="", max_length=100)
    stage: str = Field(default="New Lead", max_length=50)
    tags: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=5000)


class CompanyPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    website: str | None = Field(default=None, max_length=500)
    industry: str | None = Field(default=None, max_length=150)
    category: str | None = Field(default=None, max_length=150)
    website_status: Literal["", "listed", "not_listed", "unknown"] | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    reviews_count: int | None = Field(default=None, ge=0)
    operating_status: Literal["", "OPERATIONAL", "CLOSED_TEMPORARILY", "CLOSED_PERMANENTLY", "UNKNOWN"] | None = None
    metrics_data_source: str | None = Field(default=None, max_length=500)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=100)
    contact_data_source: str | None = Field(default=None, max_length=500)
    profile_data_source: str | None = Field(default=None, max_length=500)
    country: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=2000)
    source: str | None = Field(default=None, max_length=100)
    assigned_to: str | None = Field(default=None, max_length=100)
    stage: str | None = Field(default=None, max_length=50)
    tags: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=5000)


class PlaceLink(BaseModel):
    place_id: str = Field(min_length=1, max_length=255)


class ContactIn(BaseModel):
    company_id: int | None = None
    first_name: str = Field(min_length=1, max_length=150)
    last_name: str = Field(default="", max_length=150)
    job_title: str = Field(default="", max_length=150)
    email: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=100)
    whatsapp: str = Field(default="", max_length=100)
    data_source: str = Field(default="", max_length=500)
    preferred_channel: Literal["email", "phone", "whatsapp", "none"] = "email"
    timezone: str = Field(default="", max_length=100)
    consent: bool = False
    whatsapp_consent: bool = False
    whatsapp_consent_note: str = Field(default="", max_length=1000)
    whatsapp_consent_at: datetime | None = None
    whatsapp_consent_source: str = Field(default="", max_length=255)
    whatsapp_consent_scope: str = Field(default="", max_length=255)
    whatsapp_consent_evidence: str = Field(default="", max_length=2000)
    whatsapp_opted_out: bool = False
    assigned_to: str = Field(default="", max_length=100)
    notes: str = Field(default="", max_length=5000)


class ContactPatch(BaseModel):
    company_id: int | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=150)
    last_name: str | None = Field(default=None, max_length=150)
    job_title: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=100)
    whatsapp: str | None = Field(default=None, max_length=100)
    data_source: str | None = Field(default=None, max_length=500)
    preferred_channel: Literal["email", "phone", "whatsapp", "none"] | None = None
    timezone: str | None = Field(default=None, max_length=100)
    consent: bool | None = None
    whatsapp_consent: bool | None = None
    whatsapp_consent_note: str | None = Field(default=None, max_length=1000)
    whatsapp_consent_at: datetime | None = None
    whatsapp_consent_source: str | None = Field(default=None, max_length=255)
    whatsapp_consent_scope: str | None = Field(default=None, max_length=255)
    whatsapp_consent_evidence: str | None = Field(default=None, max_length=2000)
    whatsapp_opted_out: bool | None = None
    assigned_to: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=5000)


class DealIn(BaseModel):
    company_id: int
    contact_id: int | None = None
    title: str = Field(min_length=1, max_length=255)
    stage_id: int
    value: Decimal = Field(default=Decimal("0"), ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    probability: int = Field(default=0, ge=0, le=100)
    priority: Literal["low", "normal", "high"] = "normal"
    service: str = Field(default="", max_length=150)
    project_scope: str = Field(default="", max_length=5000)
    agreed_value: Decimal | None = Field(default=None, ge=0)
    project_start: datetime | None = None
    expected_delivery: datetime | None = None
    related_proposal: str = Field(default="", max_length=500)
    related_quotation: str = Field(default="", max_length=500)
    assigned_to: str = Field(default="", max_length=100)
    expected_close: datetime | None = None
    next_action: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=5000)


class DealPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    contact_id: int | None = None
    value: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    probability: int | None = Field(default=None, ge=0, le=100)
    priority: Literal["low", "normal", "high"] | None = None
    service: str | None = Field(default=None, max_length=150)
    project_scope: str | None = Field(default=None, max_length=5000)
    agreed_value: Decimal | None = Field(default=None, ge=0)
    project_start: datetime | None = None
    expected_delivery: datetime | None = None
    related_proposal: str | None = Field(default=None, max_length=500)
    related_quotation: str | None = Field(default=None, max_length=500)
    assigned_to: str | None = Field(default=None, max_length=100)
    expected_close: datetime | None = None
    next_action: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=5000)


class StageMove(BaseModel):
    stage_id: int


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    company_id: int | None = None
    contact_id: int | None = None
    deal_id: int | None = None
    assigned_to: str = Field(default="", max_length=100)
    due_at: datetime | None = None
    priority: Literal["low", "normal", "high"] = "normal"
    notes: str = Field(default="", max_length=5000)


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    assigned_to: str | None = Field(default=None, max_length=100)
    due_at: datetime | None = None
    completed: bool | None = None
    priority: Literal["low", "normal", "high"] | None = None
    notes: str | None = Field(default=None, max_length=5000)


class StageIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    position: int = Field(ge=0)


class StagePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    position: int | None = Field(default=None, ge=0)


class NoteIn(BaseModel):
    detail: str = Field(min_length=1, max_length=5000)
    company_id: int | None = None
    contact_id: int | None = None
    deal_id: int | None = None


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=1024)
    role: Literal["sales_manager", "sales_executive", "project_manager", "finance"]


class UserPatch(BaseModel):
    role: Literal["sales_manager", "sales_executive", "project_manager", "finance"] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=1024)


@router.get("/me")
def me(user: dict = Depends(actor)):
    return user


@router.get("/users")
def users(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    rows = [_out(r) for r in db.scalars(select(CRMUser).order_by(CRMUser.username))]
    return [{"username": get_settings().admin_username, "role": "owner", "active": True}, *rows]


@router.post("/users", status_code=201)
def create_user(body: UserIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    if body.username == get_settings().admin_username.strip():
        raise HTTPException(409, "That username is reserved.")
    row = CRMUser(username=body.username, password_hash=password_hash.hash(body.password), role=body.role, active=True)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A user with that username already exists.")
    return _out(row)


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = db.get(CRMUser, user_id)
    if not row:
        raise HTTPException(404, "User not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, "password_hash" if key == "password" else key, password_hash.hash(value) if key == "password" else value)
    db.commit()
    return _out(row)


@router.get("/companies")
def companies(q: str = Query(default="", max_length=200), user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Company).where(Company.crm_saved.is_(True))
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    if q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Company.name.ilike(needle), Company.email.ilike(needle), Company.city.ilike(needle), Company.tags.ilike(needle)))
    return [_out(row) for row in db.scalars(stmt.order_by(Company.updated_at.desc()).limit(500))]


@router.get("/prospects")
async def prospects(request: Request, limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0), include_live: bool = False, user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Company).where(Company.place_id.is_not(None), Company.crm_saved.is_(True))
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    companies = db.scalars(stmt.order_by(Company.created_at.desc(), Company.id.desc()).offset(offset).limit(limit)).all()
    if include_live and len(companies) > 10:
        raise HTTPException(422, "Load at most 10 live prospect details at a time.")
    details = await asyncio.gather(*(request.app.state.places.details(row.place_id) for row in companies), return_exceptions=True) if include_live else [None] * len(companies)
    company_ids = [row.id for row in companies]
    leads = db.execute(select(Lead.company_id, Lead.id, Lead.contact_id).where(Lead.company_id.in_(company_ids))).all() if company_ids else []
    lead_by_company = {}
    for company_id, lead_id, contact_id in leads:
        lead_by_company.setdefault(company_id, (lead_id, contact_id))
    items = []
    for row, detail in zip(companies, details):
        lead_id, contact_id = lead_by_company.get(row.id, (None, None))
        items.append({**_out(row), "lead_id": lead_id, "contact_id": contact_id, "live_loaded": include_live,
                      "live_place": detail if isinstance(detail, dict) else None,
                      "live_error": detail.message if isinstance(detail, PlacesError) else None})
    return {"total": total, "items": items}


@router.post("/companies", status_code=201)
def create_company(body: CompanyIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    data = body.model_dump()
    _check_independent_company_sources(data)
    if data["source"] == "Google Maps Place ID" and not independent_source(data["profile_data_source"]):
        raise HTTPException(422, "Record an independent source for a Google-linked company profile.")
    if (data["email"].strip() or data["phone"].strip()) and (len(data["contact_data_source"].strip()) < 3 or not independent_source(data["contact_data_source"])):
        raise HTTPException(422, "Record the independent source and permission basis for company contact details.")
    if user["role"] == "sales_executive" or not data["assigned_to"]:
        data["assigned_to"] = user["username"]
    row = Company(**data)
    db.add(row)
    db.flush()
    _business_contact(db, row, user)
    _log(db, user, "company.created", row.name, company_id=row.id)
    db.commit()
    return _out(row)


@router.post("/companies/from-place", status_code=201)
def company_from_place(body: PlaceLink, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    place_id = body.place_id.strip()
    if not place_id:
        raise HTTPException(422, "Place ID is required.")
    try:
        lead, row, contact, _ = link_saved_place(db, place_id, user)
        provider = getattr(request.app.state, "business_enrichment_provider", None)
        if provider:
            previous = (row.email.strip(), row.phone.strip())
            result = provider.lookup(row)
            changed = apply_authorized_enrichment(row, result) if result else set()
            if changed:
                contact = _business_contact(db, row, user, previous) or contact
                _log(db, user, "company.enriched", ", ".join(sorted(changed)), company_id=row.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        lead, row, contact, _ = link_saved_place(db, place_id, user)
        db.commit()
    return {**_out(row), "lead_id": lead.id, "contact_id": contact.id if contact else None}


@router.get("/places/status")
def place_crm_status(place_id: str = Query(min_length=1, max_length=255), user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = db.scalar(select(Company).where(Company.place_id == place_id, Company.crm_saved.is_(True)))
    if row and user["role"] == "sales_executive" and row.assigned_to != user["username"]:
        row = None
    return {"isSavedToCRM": bool(row), "crmCompanyId": row.id if row else None}


@router.get("/companies/{company_id}")
async def company_detail(company_id: int, request: Request, include_live: bool = True, user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = _visible_company(db, company_id, user)
    imported_by_company, imported_by_place = authorized_import_matches(
        db, {row.id}, {row.place_id} if row.place_id else set())
    imported = imported_by_company.get(row.id) or imported_by_place.get(row.place_id)
    live_place = None
    live_error = None
    if row.place_id and include_live:
        try:
            live_place = await request.app.state.places.details(row.place_id)
        except PlacesError as exc:
            live_error = exc.message
    lead = db.scalar(select(Lead).where(Lead.company_id == row.id))
    return {
        **_out(row),
        "lead_id": lead.id if lead else None,
        "live_place": live_place,
        "live_error": live_error,
        "resolved_details": resolve_business_details(row, live_place, *(imported or (None, None))),
        "outreach_name": authorized_company_name(row) or (imported[0].name if imported and imported[1].outreach_permitted else ""),
        "contacts": [_out(r) for r in db.scalars(select(Contact).where(Contact.company_id == row.id).order_by(Contact.created_at.desc()))],
        "deals": [_out(r) for r in db.scalars(select(Deal).where(Deal.company_id == row.id).order_by(Deal.created_at.desc()))],
        "tasks": [_out(r) for r in db.scalars(select(CRMTask).where(CRMTask.company_id == row.id).order_by(CRMTask.created_at.desc()))],
        "activities": [_out(r) for r in db.scalars(select(Activity).where(Activity.company_id == row.id).order_by(Activity.created_at.desc()).limit(100))],
        "engagements": [_out(r) for r in db.scalars(select(Engagement).where(Engagement.company_id == row.id).order_by(Engagement.occurred_at.desc()).limit(100))],
    }


@router.patch("/companies/{company_id}")
def update_company(company_id: int, body: CompanyPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    row = _visible_company(db, company_id, user)
    changes = body.model_dump(exclude_unset=True)
    profile_keys = {"name", "website", "industry", "category", "website_status", "address", "city", "state", "country"}
    if row.place_id and profile_keys.intersection(changes):
        resulting_source = changes.get("profile_data_source", row.profile_data_source) or ""
        if any(changes.get(key) not in (None, "") for key in profile_keys.intersection(changes)) and not independent_source(resulting_source):
            raise HTTPException(422, "Record an independent source for CRM business-profile details; live Google fields stay read-only.")
    _check_independent_company_sources({
        key: changes.get(key, getattr(row, key))
        for key in ("category", "website_status", "profile_data_source", "rating", "reviews_count", "operating_status", "metrics_data_source")
    })
    if user["role"] == "sales_executive" and "assigned_to" in changes:
        raise HTTPException(403, "Only a manager can reassign records.")
    if any(key in changes for key in ("email", "phone", "contact_data_source")):
        resulting_email = changes.get("email", row.email) or ""
        resulting_phone = changes.get("phone", row.phone) or ""
        resulting_source = changes.get("contact_data_source", row.contact_data_source) or ""
        if (resulting_email.strip() or resulting_phone.strip()) and (len(resulting_source.strip()) < 3 or not independent_source(resulting_source)):
            raise HTTPException(422, "Record the independent source and permission basis for company contact details.")
    previous = (row.email.strip(), row.phone.strip())
    for key, value in changes.items():
        setattr(row, key, value)
    if any(key in changes for key in ("email", "phone", "contact_data_source")):
        _business_contact(db, row, user, previous)
    _log(db, user, "company.updated", ", ".join(changes), company_id=row.id)
    db.commit()
    return _out(row)


@router.get("/contacts")
def contacts(q: str = Query(default="", max_length=200), company_id: int | None = None, user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Contact)
    if company_id is not None:
        _visible_company(db, company_id, user)
        stmt = stmt.where(Contact.company_id == company_id)
    if user["role"] == "sales_executive":
        stmt = stmt.where(or_(Contact.assigned_to == user["username"], Contact.company_id.in_(select(Company.id).where(Company.assigned_to == user["username"]))))
    if q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Contact.first_name.ilike(needle), Contact.last_name.ilike(needle), Contact.email.ilike(needle)))
    rows = db.scalars(stmt.order_by(Contact.updated_at.desc()).limit(500)).all()
    last_sent = dict(db.execute(select(EmailMessage.contact_id, func.max(EmailMessage.sent_at)).where(EmailMessage.status == "sent", EmailMessage.contact_id.in_([row.id for row in rows])).group_by(EmailMessage.contact_id)).all()) if rows else {}
    return [{**_out(row), "last_contacted_at": last_sent.get(row.id)} for row in rows]


@router.post("/contacts", status_code=201)
def create_contact(body: ContactIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    data = body.model_dump()
    if body.company_id is not None:
        _visible_company(db, body.company_id, user)
    if body.whatsapp_consent and not body.whatsapp_consent_note.strip():
        raise HTTPException(422, "Record how WhatsApp opt-in was obtained before enabling it.")
    if body.whatsapp_consent and body.whatsapp_opted_out:
        raise HTTPException(422, "An opted-out contact cannot have active WhatsApp consent.")
    if user["role"] == "sales_executive" or not data["assigned_to"]:
        data["assigned_to"] = user["username"]
    if body.email and db.scalar(select(Contact.id).where(func.lower(Contact.email) == body.email.strip().lower())):
        raise HTTPException(409, "A contact with that email already exists.")
    row = Contact(**data)
    db.add(row)
    db.flush()
    if row.company_id:
        for lead in db.scalars(select(Lead).where(Lead.company_id == row.company_id, Lead.contact_id.is_(None))):
            lead.contact_id = row.id
    _log(db, user, "contact.created", f"{row.first_name} {row.last_name}".strip(), company_id=row.company_id, contact_id=row.id)
    db.commit()
    return _out(row)


@router.patch("/contacts/{contact_id}")
def update_contact(contact_id: int, body: ContactPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    row = db.get(Contact, contact_id)
    if not row:
        raise HTTPException(404, "Contact not found.")
    if row.company_id is not None:
        _visible_company(db, row.company_id, user)
    elif user["role"] == "sales_executive" and row.assigned_to != user["username"]:
        raise HTTPException(404, "Contact not found.")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("whatsapp_consent", row.whatsapp_consent) and not (changes.get("whatsapp_consent_note", row.whatsapp_consent_note) or "").strip():
        raise HTTPException(422, "Record how WhatsApp opt-in was obtained before enabling it.")
    if changes.get("whatsapp_consent", row.whatsapp_consent) and changes.get("whatsapp_opted_out", row.whatsapp_opted_out):
        raise HTTPException(422, "An opted-out contact cannot have active WhatsApp consent.")
    if "company_id" in changes and changes["company_id"] is not None:
        _visible_company(db, changes["company_id"], user)
    if "company_id" in changes and changes["company_id"] != row.company_id:
        if db.scalar(select(Deal.id).where(Deal.contact_id == row.id).limit(1)):
            raise HTTPException(422, "Move or detach this contact's deals before changing the company.")
    if user["role"] == "sales_executive" and "assigned_to" in changes:
        raise HTTPException(403, "Only a manager can reassign records.")
    for key, value in changes.items():
        setattr(row, key, value)
    if "company_id" in changes:
        for lead in db.scalars(select(Lead).where(Lead.contact_id == row.id)):
            if lead.company_id != row.company_id:
                lead.contact_id = None
    _log(db, user, "contact.updated", ", ".join(changes), company_id=row.company_id, contact_id=row.id)
    db.commit()
    return _out(row)


@router.get("/contacts/{contact_id}")
async def contact_detail(contact_id: int, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = db.get(Contact, contact_id)
    if not row:
        raise HTTPException(404, "Contact not found.")
    if row.company_id is not None:
        _visible_company(db, row.company_id, user)
    elif user["role"] == "sales_executive" and row.assigned_to != user["username"]:
        raise HTTPException(404, "Contact not found.")
    company = db.get(Company, row.company_id) if row.company_id else None
    imported = None
    if company:
        by_company, by_place = authorized_import_matches(
            db, {company.id}, {company.place_id} if company.place_id else set())
        imported = by_company.get(company.id) or by_place.get(company.place_id)
    display_name = resolve_business_details(company, None, *(imported or (None, None)))["name"]["value"] if company else ""
    outreach_name = authorized_company_name(company) or (imported[0].name if imported and imported[1].outreach_permitted else "")
    live_place = None
    if company and company.place_id:
        try:
            live_place = await request.app.state.places.details(company.place_id)
        except PlacesError:
            pass
    return {
        **_out(row),
        "company": {**_out(company), "display_name": display_name, "outreach_name": outreach_name} if company else None,
        "live_place": live_place,
        "lead_id": db.scalar(select(Lead.id).where(Lead.contact_id == row.id)),
        "deals": [_out(r) for r in db.scalars(select(Deal).where(Deal.contact_id == row.id))],
        "activities": [_out(r) for r in db.scalars(select(Activity).where(Activity.contact_id == row.id).order_by(Activity.created_at.desc()).limit(100))],
        "engagements": [_out(r) for r in db.scalars(select(Engagement).where(Engagement.contact_id == row.id).order_by(Engagement.occurred_at.desc()).limit(100))],
    }


@router.get("/stages")
def stages(db: Session = Depends(get_db)):
    return [_out(r) for r in db.scalars(select(PipelineStage).order_by(PipelineStage.position))]


@router.post("/stages", status_code=201)
def create_stage(body: StageIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = PipelineStage(name=body.name, position=body.position, kind="open")
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Stage name already exists.")
    return _out(row)


@router.patch("/stages/{stage_id}")
def update_stage(stage_id: int, body: StagePatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = db.get(PipelineStage, stage_id)
    if not row:
        raise HTTPException(404, "Stage not found.")
    if row.kind in {"won", "lost"} and body.name and body.name != row.name:
        raise HTTPException(422, "Won and Lost names cannot be changed.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Stage name already exists.")
    return _out(row)


@router.get("/deals")
def deals(user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Deal)
    if user["role"] == "sales_executive":
        stmt = stmt.where(Deal.company_id.in_(select(Company.id).where(Company.assigned_to == user["username"])))
    return [_out(r) for r in db.scalars(stmt.order_by(Deal.updated_at.desc()).limit(500))]


@router.post("/deals", status_code=201)
def create_deal(body: DealIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    _visible_company(db, body.company_id, user)
    if not db.get(PipelineStage, body.stage_id):
        raise HTTPException(422, "Pipeline stage not found.")
    if body.contact_id and not db.scalar(select(Contact.id).where(Contact.id == body.contact_id, Contact.company_id == body.company_id)):
        raise HTTPException(422, "Contact is not associated with this company.")
    data = body.model_dump()
    if user["role"] == "sales_executive" or not data["assigned_to"]:
        data["assigned_to"] = user["username"]
    row = Deal(**data)
    db.add(row)
    db.flush()
    _log(db, user, "deal.created", row.title, company_id=row.company_id, deal_id=row.id)
    db.commit()
    return _out(row)


@router.patch("/deals/{deal_id}")
def update_deal(deal_id: int, body: DealPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    row = db.get(Deal, deal_id)
    if not row:
        raise HTTPException(404, "Deal not found.")
    _visible_company(db, row.company_id, user)
    changes = body.model_dump(exclude_unset=True)
    if "contact_id" in changes and changes["contact_id"] is not None and not db.scalar(select(Contact.id).where(Contact.id == changes["contact_id"], Contact.company_id == row.company_id)):
        raise HTTPException(422, "Contact is not associated with this company.")
    if user["role"] == "sales_executive" and "assigned_to" in changes:
        raise HTTPException(403, "Only a manager can reassign records.")
    for key, value in changes.items():
        setattr(row, key, value)
    _log(db, user, "deal.updated", ", ".join(changes), company_id=row.company_id, deal_id=row.id)
    db.commit()
    return _out(row)


@router.post("/deals/{deal_id}/move")
def move_deal(deal_id: int, body: StageMove, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    row = db.get(Deal, deal_id)
    if not row:
        raise HTTPException(404, "Deal not found.")
    _visible_company(db, row.company_id, user)
    stage = db.get(PipelineStage, body.stage_id)
    if not stage:
        raise HTTPException(422, "Pipeline stage not found.")
    if row.stage_id != stage.id:
        old = db.get(PipelineStage, row.stage_id)
        row.stage_id = stage.id
        row.stage_changed_at = datetime.now(timezone.utc)
        _log(db, user, "deal.moved", f"{old.name if old else '?'} → {stage.name}", company_id=row.company_id, deal_id=row.id)
        db.commit()
    return _out(row)


@router.get("/tasks")
def tasks(completed: bool | None = None, user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(CRMTask)
    if user["role"] in {"sales_executive", "project_manager"}:
        stmt = stmt.where(CRMTask.assigned_to == user["username"])
    if completed is not None:
        stmt = stmt.where(CRMTask.completed == completed)
    return [_out(r) for r in db.scalars(stmt.order_by(CRMTask.completed, CRMTask.due_at, CRMTask.created_at.desc()).limit(500))]


@router.post("/tasks", status_code=201)
def create_task(body: TaskIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES | {"project_manager"})
    data = body.model_dump()
    if body.company_id is not None:
        _visible_company(db, body.company_id, user)
    related_company_id = body.company_id
    if body.contact_id:
        contact = db.get(Contact, body.contact_id)
        if not contact or (body.company_id and contact.company_id != body.company_id):
            raise HTTPException(422, "Contact does not match the company.")
        if contact.company_id is None and user["role"] == "sales_executive" and contact.assigned_to != user["username"]:
            raise HTTPException(404, "Contact not found.")
        related_company_id = related_company_id or contact.company_id
    if body.deal_id:
        deal = db.get(Deal, body.deal_id)
        if not deal or (body.company_id and deal.company_id != body.company_id):
            raise HTTPException(422, "Deal does not match the company.")
        if body.contact_id and contact.company_id != deal.company_id:
            raise HTTPException(422, "Contact does not match the deal company.")
        if related_company_id and deal.company_id != related_company_id:
            raise HTTPException(422, "Deal does not match the contact.")
        related_company_id = related_company_id or deal.company_id
    if related_company_id is not None:
        _visible_company(db, related_company_id, user)
        data["company_id"] = related_company_id
    if user["role"] in {"sales_executive", "project_manager"} or not data["assigned_to"]:
        data["assigned_to"] = user["username"]
    row = CRMTask(**data)
    db.add(row)
    db.flush()
    _log(db, user, "task.created", row.title, company_id=row.company_id, contact_id=row.contact_id, deal_id=row.deal_id)
    db.commit()
    return _out(row)


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, body: TaskPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES | {"project_manager"})
    row = db.get(CRMTask, task_id)
    if not row or (user["role"] in {"sales_executive", "project_manager"} and row.assigned_to != user["username"]):
        raise HTTPException(404, "Task not found.")
    changes = body.model_dump(exclude_unset=True)
    if user["role"] in {"sales_executive", "project_manager"} and "assigned_to" in changes:
        raise HTTPException(403, "Only a manager can reassign records.")
    for key, value in changes.items():
        setattr(row, key, value)
    _log(db, user, "task.updated", ", ".join(changes), company_id=row.company_id, contact_id=row.contact_id, deal_id=row.deal_id)
    db.commit()
    return _out(row)


@router.get("/activities")
def activities(company_id: int | None = None, user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Activity)
    if company_id is not None:
        _visible_company(db, company_id, user)
        stmt = stmt.where(Activity.company_id == company_id)
    elif user["role"] == "sales_executive":
        stmt = stmt.where(Activity.company_id.in_(select(Company.id).where(Company.assigned_to == user["username"])))
    return [_out(r) for r in db.scalars(stmt.order_by(Activity.created_at.desc()).limit(100))]


@router.post("/activities", status_code=201)
def add_note(body: NoteIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES | {"project_manager"})
    company_id = body.company_id
    if body.contact_id:
        contact = db.get(Contact, body.contact_id)
        if not contact:
            raise HTTPException(404, "Contact not found.")
        if contact.company_id is None and user["role"] == "sales_executive" and contact.assigned_to != user["username"]:
            raise HTTPException(404, "Contact not found.")
        if company_id and contact.company_id != company_id:
            raise HTTPException(422, "Contact does not match the company.")
        company_id = company_id or contact.company_id
    if body.deal_id:
        deal = db.get(Deal, body.deal_id)
        if not deal or (company_id and deal.company_id != company_id):
            raise HTTPException(422, "Deal does not match the company.")
        if body.contact_id and contact.company_id != deal.company_id:
            raise HTTPException(422, "Contact does not match the deal company.")
        company_id = company_id or deal.company_id
    if company_id:
        _visible_company(db, company_id, user)
    if not any((company_id, body.contact_id, body.deal_id)):
        raise HTTPException(422, "A company, contact, or deal is required.")
    row = Activity(actor=user["username"], action="note.added", detail=body.detail, company_id=company_id, contact_id=body.contact_id, deal_id=body.deal_id)
    db.add(row)
    db.commit()
    return _out(row)


@router.get("/dashboard")
def dashboard(user: dict = Depends(actor), db: Session = Depends(get_db)):
    company_ids = select(Company.id).where(Company.crm_saved.is_(True))
    if user["role"] == "sales_executive":
        company_ids = company_ids.where(Company.assigned_to == user["username"])
    open_deals = select(Deal).join(PipelineStage, Deal.stage_id == PipelineStage.id).where(PipelineStage.kind == "open", Deal.company_id.in_(company_ids)).subquery()
    now = datetime.now(timezone.utc)
    task_scope = CRMTask.assigned_to == user["username"] if user["role"] in {"sales_executive", "project_manager"} else True
    contact_scope = Contact.company_id.in_(company_ids)
    if user["role"] == "sales_executive":
        contact_scope = or_(contact_scope, (Contact.company_id.is_(None) & (Contact.assigned_to == user["username"])))
    else:
        contact_scope = or_(contact_scope, Contact.company_id.is_(None))
    return {
        "saved_prospects": db.scalar(select(func.count(Lead.id))) or 0,
        "companies": db.scalar(select(func.count(Company.id)).where(Company.id.in_(company_ids))) or 0,
        "contacts": db.scalar(select(func.count(Contact.id)).where(contact_scope)) or 0,
        "open_deals": db.scalar(select(func.count()).select_from(open_deals)) or 0,
        "expected_value": float(db.scalar(select(func.coalesce(func.sum(open_deals.c.value * open_deals.c.probability / 100), 0))) or 0),
        "won_deals": db.scalar(select(func.count(Deal.id)).join(PipelineStage).where(PipelineStage.kind == "won", Deal.company_id.in_(company_ids))) or 0,
        "lost_deals": db.scalar(select(func.count(Deal.id)).join(PipelineStage).where(PipelineStage.kind == "lost", Deal.company_id.in_(company_ids))) or 0,
        "tasks_due": db.scalar(select(func.count(CRMTask.id)).where(task_scope, CRMTask.completed.is_(False), CRMTask.due_at <= now)) or 0,
        "recent_activity": [_out(r) for r in db.scalars(select(Activity).where(Activity.company_id.in_(company_ids)).order_by(Activity.created_at.desc()).limit(8))],
    }
