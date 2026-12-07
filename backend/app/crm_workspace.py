"""Business-centred contact workspace. Google listing details are display-only."""
import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .auth import require_user
from .business_details import authorized_import_filter, authorized_import_matches, exportable_business_details
from .crm import WRITE_ROLES, _allow, _log, _out, _visible_company, actor
from .db import get_db
from .models import Activity, Company, Contact, CRMTask, Deal, EmailMessage, Engagement, ImportedBusiness, PipelineStage, QualifiedLead, WhatsAppMessage
from .places import PlacesError

router = APIRouter(prefix="/api/crm", dependencies=[Depends(require_user)])

SALES_STATUSES = (
    "New", "Not Contacted", "Contacted", "Follow-up Required", "Responded",
    "Interested", "Meeting Scheduled", "Proposal Sent", "Negotiation",
    "Project Finalized", "Not Interested",
)
CALL_OUTCOMES = (
    "No Answer", "Busy", "Spoke to Reception", "Spoke to Decision Maker",
    "Interested", "Not Interested", "Requested Follow-up", "Meeting Requested",
)
CHANNELS = ("WhatsApp", "Email", "Phone Call", "In-person Meeting", "Video Meeting", "Other")
CONFIRMED_PROVIDER_STATUSES = ("submitted", "sent", "delivered", "read")


def _latest_manual(action: str):
    return (select(Engagement.status)
            .where(Engagement.company_id == Company.id, Engagement.action == action)
            .order_by(Engagement.id.desc()).limit(1).correlate(Company).scalar_subquery())


def _provider_proposal():
    return (select(WhatsAppMessage.id)
            .where(WhatsAppMessage.company_id == Company.id,
                   WhatsAppMessage.direction == "outbound", WhatsAppMessage.purpose == "proposal",
                   WhatsAppMessage.provider_message_id.is_not(None),
                   WhatsAppMessage.status.in_(CONFIRMED_PROVIDER_STATUSES))
            .correlate(Company).exists())


def _scope(stmt, user: dict):
    stmt = stmt.where(Company.crm_saved.is_(True))
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    return stmt


@router.get("/workspace")
def workspace(
    q: str = Query(default="", max_length=200), category: str = Query(default="", max_length=150),
    city: str = Query(default="", max_length=100), sales_status: str = Query(default="", max_length=40),
    assigned_to: str = Query(default="", max_length=100), proposal_sent: bool | None = None,
    called: bool | None = None, followup_due: bool | None = None, deal_created: bool | None = None,
    finalized: bool | None = None, contact_available: bool | None = None,
    min_score: int | None = Query(default=None, ge=0, le=100), include_archived: bool = False,
    sort: Literal["newest", "oldest", "name_asc", "name_desc", "status", "city"] = "newest",
    limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0),
    user: dict = Depends(actor), db: Session = Depends(get_db),
):
    stmt = _scope(select(Company), user)
    if not include_archived:
        stmt = stmt.where(Company.archived.is_(False))
    if q.strip():
        needle = f"%{q.strip()}%"
        contact_match = select(Contact.id).where(Contact.company_id == Company.id,
            or_(Contact.first_name.ilike(needle), Contact.last_name.ilike(needle), Contact.email.ilike(needle), Contact.phone.ilike(needle))).correlate(Company).exists()
        stmt = stmt.where(or_(Company.name.ilike(needle), Company.phone.ilike(needle),
                              Company.email.ilike(needle), Company.place_id.ilike(needle), contact_match,
                              authorized_import_filter(ImportedBusiness.name.ilike(needle),
                                                       ImportedBusiness.phone.ilike(needle),
                                                       ImportedBusiness.email.ilike(needle))))
    if category.strip():
        category_needle = f"%{category.strip()}%"
        stmt = stmt.where(or_(Company.category.ilike(category_needle), Company.industry.ilike(category_needle),
                              authorized_import_filter(ImportedBusiness.category.ilike(category_needle))))
    if city.strip():
        city_needle = f"%{city.strip()}%"
        stmt = stmt.where(or_(Company.city.ilike(city_needle),
                              authorized_import_filter(ImportedBusiness.city.ilike(city_needle))))
    if sales_status:
        if sales_status not in SALES_STATUSES:
            raise HTTPException(422, "Unknown sales status.")
        stmt = stmt.where(Company.sales_status == sales_status)
    if assigned_to.strip():
        stmt = stmt.where(Company.assigned_to == assigned_to.strip())
    if proposal_sent is not None:
        sent = or_(_latest_manual("whatsapp_proposal") == "confirmed", _provider_proposal())
        stmt = stmt.where(sent if proposal_sent else ~sent)
    if called is not None:
        completed = _latest_manual("phone_call") == "confirmed"
        stmt = stmt.where(completed if called else ~completed)
    if followup_due is not None:
        due = select(CRMTask.id).where(CRMTask.company_id == Company.id,
            CRMTask.completed.is_(False), CRMTask.due_at <= datetime.now(timezone.utc)).correlate(Company).exists()
        stmt = stmt.where(due if followup_due else ~due)
    if deal_created is not None:
        has_deal = select(Deal.id).where(Deal.company_id == Company.id).correlate(Company).exists()
        stmt = stmt.where(has_deal if deal_created else ~has_deal)
    if finalized is not None:
        won = select(Deal.id).join(PipelineStage, Deal.stage_id == PipelineStage.id).where(
            Deal.company_id == Company.id, PipelineStage.kind == "won").correlate(Company).exists()
        done = or_(Company.sales_status == "Project Finalized", won)
        stmt = stmt.where(done if finalized else ~done)
    if contact_available is not None:
        direct = or_(Company.phone != "", Company.email != "")
        linked = select(Contact.id).where(Contact.company_id == Company.id,
            or_(Contact.phone != "", Contact.email != "", Contact.whatsapp != "")).correlate(Company).exists()
        available = or_(direct, linked)
        stmt = stmt.where(available if contact_available else ~available)
    if min_score is not None:
        score = select(func.max(QualifiedLead.score)).where(QualifiedLead.company_id == Company.id).correlate(Company).scalar_subquery()
        stmt = stmt.where(score >= min_score)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    orders = {
        "newest": (Company.created_at.desc(), Company.id.desc()),
        "oldest": (Company.created_at.asc(), Company.id.asc()),
        "name_asc": (Company.name.asc(), Company.id.asc()),
        "name_desc": (Company.name.desc(), Company.id.desc()),
        "status": (Company.sales_status.asc(), Company.id.asc()),
        "city": (Company.city.asc(), Company.id.asc()),
    }
    rows = db.scalars(stmt.order_by(*orders[sort]).offset(offset).limit(limit)).all()
    ids = [row.id for row in rows]
    if not ids:
        return {"total": total, "items": [], "limit": limit, "offset": offset}
    imported_by_company, imported_by_place = authorized_import_matches(
        db, set(ids), {row.place_id for row in rows if row.place_id})
    contacts = defaultdict(list)
    for contact in db.scalars(select(Contact).where(Contact.company_id.in_(ids)).order_by(Contact.id)):
        contacts[contact.company_id].append(contact)
    manual = {}
    for record in db.scalars(select(Engagement).where(Engagement.company_id.in_(ids),
            Engagement.action.in_(("whatsapp_proposal", "phone_call"))).order_by(Engagement.id.desc())):
        manual.setdefault((record.company_id, record.action), record)
    provider = {}
    for message in db.scalars(select(WhatsAppMessage).where(WhatsAppMessage.company_id.in_(ids),
            WhatsAppMessage.direction == "outbound", WhatsAppMessage.purpose == "proposal",
            WhatsAppMessage.provider_message_id.is_not(None),
            WhatsAppMessage.status.in_(CONFIRMED_PROVIDER_STATUSES)).order_by(WhatsAppMessage.id.desc())):
        provider.setdefault(message.company_id, message)
    due = dict(db.execute(select(CRMTask.company_id, func.min(CRMTask.due_at)).where(
        CRMTask.company_id.in_(ids), CRMTask.completed.is_(False), CRMTask.due_at.is_not(None)).group_by(CRMTask.company_id)).all())
    deal_counts = dict(db.execute(select(Deal.company_id, func.count(Deal.id)).where(Deal.company_id.in_(ids)).group_by(Deal.company_id)).all())
    deal_values = dict(db.execute(select(Deal.company_id, func.max(Deal.value)).where(Deal.company_id.in_(ids)).group_by(Deal.company_id)).all())
    scores = dict(db.execute(select(QualifiedLead.company_id, func.max(QualifiedLead.score)).where(
        QualifiedLead.company_id.in_(ids)).group_by(QualifiedLead.company_id)).all())
    last = {}
    for model, timestamp, condition in (
        (Engagement, Engagement.occurred_at, Engagement.status == "confirmed"),
        (EmailMessage, EmailMessage.sent_at, EmailMessage.status == "sent"),
        (WhatsAppMessage, WhatsAppMessage.created_at, WhatsAppMessage.status.in_(CONFIRMED_PROVIDER_STATUSES + ("received",))),
    ):
        for company_id, moment in db.execute(select(model.company_id, func.max(timestamp)).where(
            model.company_id.in_(ids), condition).group_by(model.company_id)):
            if moment is not None and (company_id not in last or moment > last[company_id]):
                last[company_id] = moment
    items = []
    for row in rows:
        imported = imported_by_company.get(row.id) or imported_by_place.get(row.place_id)
        authorized = exportable_business_details(row, *(imported or (None, None)))
        people = [c for c in contacts[row.id] if c.contact_type == "person"]
        business = next((c for c in contacts[row.id] if c.contact_type == "business"), None)
        primary = people[0] if len(people) == 1 else business if not people else None
        proposal = manual.get((row.id, "whatsapp_proposal"))
        call = manual.get((row.id, "phone_call"))
        provider_message = provider.get(row.id)
        items.append({**_out(row),
            "authorized_details": {key: detail["value"] for key, detail in authorized.items()},
            "authorized_sources": {key: detail["source"] for key, detail in authorized.items() if detail["source"]},
            "contact_id": primary.id if primary else None,
            "contact_name": f"{primary.first_name} {primary.last_name}".strip() if primary and primary.contact_type == "person" else "",
            "contact_count": len(people),
            "phone_display": ((primary.phone or primary.whatsapp) if primary else "") or row.phone or (business.phone if business else ""),
            "email_display": primary.email if primary and primary.email else (row.email or (business.email if business else "")),
            "whatsapp_consent": bool(primary and primary.whatsapp_consent and not primary.whatsapp_opted_out),
            "proposal_sent": bool(provider_message or (proposal and proposal.status == "confirmed")),
            "proposal_source": "provider" if provider_message else "manual" if proposal and proposal.status == "confirmed" else "",
            "proposal_status": provider_message.status if provider_message else proposal.status if proposal else "",
            "proposal_at": provider_message.status_at or provider_message.created_at if provider_message else proposal.occurred_at if proposal and proposal.status == "confirmed" else None,
            "provider_message_id": provider_message.provider_message_id if provider_message else None,
            "called": bool(call and call.status == "confirmed"),
            "called_at": call.occurred_at if call and call.status == "confirmed" else None,
            "last_contacted_at": last.get(row.id),
            "next_follow_up_at": due.get(row.id),
            "deals_count": deal_counts.get(row.id, 0),
            "estimated_value": float(deal_values[row.id]) if deal_values.get(row.id) is not None else None,
            "qualification_score": scores.get(row.id),
            "live_loaded": not bool(row.place_id),
        })
    return {"total": total, "items": items, "limit": limit, "offset": offset}


class LiveCompaniesIn(BaseModel):
    company_ids: list[int] = Field(min_length=1, max_length=10)


@router.post("/workspace/live")
async def workspace_live(body: LiveCompaniesIn, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    ids = list(dict.fromkeys(body.company_ids))
    rows = []
    for company_id in ids:
        try:
            rows.append(_visible_company(db, company_id, user))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # A deleted or no-longer-visible row must not block its siblings.
            # The client marks the missing ID as failed and can refresh the page.
            continue
    async def lookup(row: Company):
        if not row.place_id:
            return None
        try:
            return await request.app.state.places.details(row.place_id)
        except PlacesError as exc:
            return exc
    details = await asyncio.gather(*(lookup(row) for row in rows), return_exceptions=True)
    return {"items": [{"id": row.id, "requested_place_id": row.place_id,
        "place": detail if isinstance(detail, dict) else None,
        "stale": detail is None and bool(row.place_id),
        "error": detail.message if isinstance(detail, PlacesError) else "Could not load listing details." if isinstance(detail, Exception) else "",
        "error_status": detail.status if isinstance(detail, PlacesError) else 502 if isinstance(detail, Exception) else None,
    } for row, detail in zip(rows, details)]}


class EngagementIn(BaseModel):
    company_id: int
    contact_id: int | None = None
    action: Literal["whatsapp_proposal", "phone_call", "conversation"]
    status: Literal["confirmed", "withdrawn"] = "confirmed"
    channel: Literal["WhatsApp", "Email", "Phone Call", "In-person Meeting", "Video Meeting", "Other"] = "Other"
    phone: str = Field(default="", max_length=100)
    summary: str = Field(default="", max_length=500)
    message_text: str = Field(default="", max_length=10000)
    outcome: str = Field(default="", max_length=50)
    notes: str = Field(default="", max_length=5000)
    next_action: str = Field(default="", max_length=500)
    reason: str = Field(default="", max_length=500)
    occurred_at: datetime | None = None
    follow_up_at: datetime | None = None
    idempotency_key: str = Field(min_length=16, max_length=100)


@router.get("/engagements")
def engagements(company_id: int | None = None, limit: int = Query(default=100, ge=1, le=200),
                user: dict = Depends(actor), db: Session = Depends(get_db)):
    stmt = select(Engagement)
    if company_id is not None:
        _visible_company(db, company_id, user)
        stmt = stmt.where(Engagement.company_id == company_id)
    elif user["role"] == "sales_executive":
        stmt = stmt.where(Engagement.company_id.in_(select(Company.id).where(Company.assigned_to == user["username"])))
    return [_out(row) for row in db.scalars(stmt.order_by(Engagement.occurred_at.desc(), Engagement.id.desc()).limit(limit))]


@router.post("/engagements", status_code=201)
def record_engagement(body: EngagementIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    previous = db.scalar(select(Engagement).where(Engagement.idempotency_key == body.idempotency_key))
    if previous:
        if previous.company_id != body.company_id or previous.action != body.action or previous.status != body.status:
            raise HTTPException(409, "This request ID belongs to a different activity.")
        _visible_company(db, previous.company_id, user)
        return _out(previous)
    company = _visible_company(db, body.company_id, user)
    if body.contact_id and not db.scalar(select(Contact.id).where(Contact.id == body.contact_id, Contact.company_id == company.id)):
        raise HTTPException(422, "Contact is not associated with this company.")
    if body.action == "conversation" and body.status != "confirmed":
        raise HTTPException(422, "A conversation cannot be withdrawn; add a correction instead.")
    if body.action == "conversation" and not body.summary.strip():
        raise HTTPException(422, "A conversation summary is required.")
    if body.action == "whatsapp_proposal" and body.channel != "WhatsApp":
        raise HTTPException(422, "A WhatsApp proposal must use the WhatsApp channel.")
    if body.action == "phone_call" and body.channel != "Phone Call":
        raise HTTPException(422, "A phone call must use the Phone Call channel.")
    if body.outcome and body.action == "phone_call" and body.outcome not in CALL_OUTCOMES:
        raise HTTPException(422, "Unknown call outcome.")
    if body.status == "withdrawn":
        if len(body.reason.strip()) < 3:
            raise HTTPException(422, "Give a reason for correcting a previously confirmed activity.")
        latest = db.scalar(select(Engagement).where(Engagement.company_id == company.id,
            Engagement.action == body.action).order_by(Engagement.id.desc()).limit(1))
        if not latest or latest.status != "confirmed":
            raise HTTPException(409, "There is no current manual confirmation to correct.")
    when = body.occurred_at or datetime.now(timezone.utc)
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    if when > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise HTTPException(422, "The activity time cannot be in the future.")
    if body.follow_up_at and body.status == "withdrawn":
        raise HTTPException(422, "A correction cannot schedule a follow-up.")
    row = Engagement(company_id=company.id, contact_id=body.contact_id,
        action=body.action, channel=body.channel, source="manual", status=body.status,
        actor=user["username"], phone=body.phone.strip(), summary=body.summary.strip(),
        message_text=body.message_text, outcome=body.outcome, notes=body.notes,
        next_action=body.next_action.strip(), reason=body.reason.strip(), occurred_at=when,
        follow_up_at=body.follow_up_at, idempotency_key=body.idempotency_key)
    db.add(row)
    db.flush()
    _log(db, user, f"engagement.{body.action}.{body.status}",
         body.reason.strip() if body.status == "withdrawn" else body.summary.strip() or body.outcome,
         company_id=company.id, contact_id=body.contact_id)
    if body.follow_up_at and body.status == "confirmed":
        db.add(CRMTask(title=body.next_action.strip() or "Follow up with prospect", company_id=company.id,
            contact_id=body.contact_id, assigned_to=company.assigned_to or user["username"],
            due_at=body.follow_up_at, notes=f"From {body.action} activity #{row.id}"))
    db.commit()
    return _out(row)


class SalesStatusIn(BaseModel):
    sales_status: str = Field(max_length=40)


@router.patch("/workspace/{company_id}/status")
def set_sales_status(company_id: int, body: SalesStatusIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    if body.sales_status not in SALES_STATUSES:
        raise HTTPException(422, "Unknown sales status.")
    company = _visible_company(db, company_id, user)
    if body.sales_status == "Project Finalized":
        raise HTTPException(422, "Use Convert to Deal / Finalize Project to confirm the agreement.")
    if company.sales_status != body.sales_status:
        before = company.sales_status
        company.sales_status = body.sales_status
        company.sales_status_changed_at = datetime.now(timezone.utc)
        _log(db, user, "sales_status.changed", f"{before} → {body.sales_status}", company_id=company.id)
        db.commit()
    return _out(company)


class ConvertIn(BaseModel):
    existing_deal_id: int | None = None
    create_another: bool = False
    contact_id: int | None = None
    stage_id: int
    title: str = Field(min_length=1, max_length=255)
    service: str = Field(default="", max_length=150)
    project_scope: str = Field(default="", max_length=5000)
    estimated_value: Decimal = Field(default=Decimal("0"), ge=0)
    agreed_value: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    project_start: datetime | None = None
    expected_delivery: datetime | None = None
    assigned_to: str = Field(default="", max_length=100)
    notes: str = Field(default="", max_length=5000)
    related_proposal: str = Field(default="", max_length=500)
    related_quotation: str = Field(default="", max_length=500)
    finalization_confirmed: bool = False


@router.post("/workspace/{company_id}/convert")
def convert_to_deal(company_id: int, body: ConvertIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    company = _visible_company(db, company_id, user)
    stage = db.get(PipelineStage, body.stage_id)
    if not stage:
        raise HTTPException(422, "Pipeline stage not found.")
    if stage.kind == "won" and not body.finalization_confirmed:
        raise HTTPException(422, "Confirm that the client agreed before marking this deal Won.")
    if body.finalization_confirmed and stage.kind != "won":
        raise HTTPException(422, "Choose the Won stage to finalize the project.")
    if body.contact_id and not db.scalar(select(Contact.id).where(Contact.id == body.contact_id, Contact.company_id == company.id)):
        raise HTTPException(422, "Contact is not associated with this company.")
    linked_contacts = db.scalars(select(Contact).where(Contact.company_id == company.id)).all()
    if body.contact_id is None and len(linked_contacts) > 1 and body.existing_deal_id is None:
        raise HTTPException(422, "Select the contact associated with this opportunity.")
    existing = db.scalars(select(Deal).where(Deal.company_id == company.id).order_by(Deal.id)).all()
    if body.existing_deal_id is None and existing and not body.create_another:
        raise HTTPException(409, "This company already has a deal. Select one to update, or explicitly choose Create another deal.")
    if body.existing_deal_id:
        deal = db.get(Deal, body.existing_deal_id)
        if not deal or deal.company_id != company.id:
            raise HTTPException(422, "The selected deal does not belong to this company.")
        action = "deal.updated_from_contacts"
    else:
        deal = Deal(company_id=company.id, stage_id=stage.id, title=body.title,
            assigned_to=company.assigned_to or user["username"])
        db.add(deal)
        action = "deal.created_from_contacts"
    deal.contact_id = body.contact_id or deal.contact_id or (linked_contacts[0].id if len(linked_contacts) == 1 else None)
    deal.stage_id = stage.id
    deal.stage_changed_at = datetime.now(timezone.utc)
    deal.title = body.title.strip()
    deal.service = body.service.strip()
    deal.project_scope = body.project_scope
    deal.value = body.estimated_value
    deal.agreed_value = body.agreed_value
    deal.currency = body.currency.upper()
    deal.project_start = body.project_start
    deal.expected_delivery = body.expected_delivery
    deal.assigned_to = user["username"] if user["role"] == "sales_executive" else body.assigned_to.strip() or company.assigned_to or user["username"]
    deal.notes = body.notes
    deal.related_proposal = body.related_proposal
    deal.related_quotation = body.related_quotation
    if stage.kind == "won":
        company.sales_status = "Project Finalized"
    elif stage.name in SALES_STATUSES and company.sales_status != "Project Finalized":
        company.sales_status = stage.name
    company.sales_status_changed_at = datetime.now(timezone.utc)
    db.flush()
    _log(db, user, action, f"{deal.title} → {stage.name}", company_id=company.id,
         contact_id=deal.contact_id, deal_id=deal.id)
    db.commit()
    return _out(deal)


class BulkIn(BaseModel):
    company_ids: list[int] = Field(min_length=1, max_length=100)
    action: Literal["status", "assign", "followup", "tags", "archive", "unarchive"]
    value: str = Field(default="", max_length=500)
    due_at: datetime | None = None


@router.post("/workspace/bulk")
def bulk_workspace(body: BulkIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, WRITE_ROLES)
    ids = list(dict.fromkeys(body.company_ids))
    rows = [_visible_company(db, company_id, user) for company_id in ids]
    if body.action == "assign":
        _allow(user, {"owner", "sales_manager"})
        if not body.value.strip():
            raise HTTPException(422, "Choose a salesperson.")
    if body.action == "status" and (body.value not in SALES_STATUSES or body.value == "Project Finalized"):
        raise HTTPException(422, "Choose a valid status; finalization requires the deal workflow.")
    if body.action == "followup" and not body.due_at:
        raise HTTPException(422, "Choose a follow-up date and time.")
    if body.action == "tags" and not body.value.strip():
        raise HTTPException(422, "Enter at least one tag.")
    for row in rows:
        if body.action == "status":
            row.sales_status = body.value
            row.sales_status_changed_at = datetime.now(timezone.utc)
        elif body.action == "assign":
            row.assigned_to = body.value.strip()
        elif body.action == "followup":
            existing = db.scalar(select(CRMTask.id).where(CRMTask.company_id == row.id,
                CRMTask.title == "Follow up with prospect", CRMTask.due_at == body.due_at,
                CRMTask.completed.is_(False)).limit(1))
            if not existing:
                db.add(CRMTask(title="Follow up with prospect", company_id=row.id,
                    assigned_to=row.assigned_to or user["username"], due_at=body.due_at))
        elif body.action == "tags":
            current = [tag.strip() for tag in row.tags.split(",") if tag.strip()]
            for tag in [tag.strip() for tag in body.value.split(",") if tag.strip()]:
                if tag.casefold() not in {existing.casefold() for existing in current}:
                    current.append(tag)
            row.tags = ", ".join(current)[:500]
        elif body.action in {"archive", "unarchive"}:
            row.archived = body.action == "archive"
        _log(db, user, f"workspace.bulk.{body.action}", body.value[:200], company_id=row.id)
    db.commit()
    return {"updated": len(rows)}
