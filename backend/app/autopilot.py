"""Scheduled, budgeted Overture acquisition into an editable human outreach queue.

The scheduler only reserves and queues work. Each queue delivery scans one tile
or scores at most fifty candidates, so no request needs to run forever.
"""
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .bulk import SaveBusinesses, save_businesses
from .config import get_settings
from .crm import _allow, _out, actor
from .db import SessionLocal, get_db
from .models import (AutoPilotCampaign, AutoPilotRun, AutoPilotSettings, BulkCampaign, BulkCandidate,
                     BusinessSettings, Contact, CRMTask, EmailMessage, EmailTemplate, ImportedBusiness,
                     QualifiedLead, WhatsAppMessage)
from .overture import Search, _release, create_campaign as create_overture_campaign

router = APIRouter(prefix="/api/crm/autopilot", tags=["AutoPilot"])
DEFAULT_WEIGHTS = {"website": 25, "contact": 25, "industry": 25, "geography": 10, "quality": 15}


def _now():
    return datetime.now(timezone.utc)


def _weights(db: Session):
    row = db.get(AutoPilotSettings, 1)
    return json.loads(row.weights_json) if row else DEFAULT_WEIGHTS.copy()


class WeightsIn(BaseModel):
    website: int = Field(ge=0, le=100)
    contact: int = Field(ge=0, le=100)
    industry: int = Field(ge=0, le=100)
    geography: int = Field(ge=0, le=100)
    quality: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def total(self):
        if sum(self.model_dump().values()) != 100:
            raise ValueError("Scoring weights must total 100.")
        return self


@router.get("/settings")
def settings(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return {"weights": _weights(db), "scheduler": "daily", "source": "Overture Places",
            "limitations": "Overture does not provide ratings or review counts. Missing website means not listed, not proven absent."}


@router.put("/settings")
def update_settings(body: WeightsIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(AutoPilotSettings, 1)
    if row is None:
        row = AutoPilotSettings(id=1)
        db.add(row)
    row.weights_json = body.model_dump_json()
    db.commit()
    return {"weights": body.model_dump()}


class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    targets: list[Search] = Field(min_length=1, max_length=12)
    frequency: Literal["daily", "weekly"] = "daily"
    service_name: str = Field(default="Website Development", min_length=2, max_length=150)
    minimum_score: int = Field(default=60, ge=0, le=100)
    auto_import: Literal["disabled", "high", "medium_high", "custom"] = "disabled"
    daily_import_cap: int = Field(default=25, ge=0, le=500)
    require_phone: bool = False
    require_email: bool = False
    excluded_industries: list[str] = Field(default_factory=list, max_length=30)
    approved_budget: bool = False

    @model_validator(mode="after")
    def budget_approved(self):
        if not self.approved_budget:
            raise ValueError("Review and approve the Overture tile and hosted-processing budget.")
        return self


def _campaign_out(row: AutoPilotCampaign):
    return {**_out(row), "config": json.loads(row.config_json)}


@router.get("/campaigns")
def campaigns(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_campaign_out(row) for row in db.scalars(select(AutoPilotCampaign).order_by(AutoPilotCampaign.id.desc()))]


@router.post("/campaigns", status_code=201)
def add_campaign(body: CampaignIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    config = body.model_dump(mode="json", exclude={"name", "frequency", "approved_budget"})
    for target in config["targets"]:
        target["approve_estimate"] = False
    config["seen_releases"] = {}
    row = AutoPilotCampaign(name=body.name.strip(), config_json=json.dumps(config), created_by=user["username"],
                            frequency_days=1 if body.frequency == "daily" else 7, enabled=False,
                            last_release="", error="")
    db.add(row)
    db.commit()
    return _campaign_out(row)


class EnabledIn(BaseModel):
    enabled: bool


@router.patch("/campaigns/{campaign_id}/state")
def campaign_state(campaign_id: int, body: EnabledIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(AutoPilotCampaign, campaign_id)
    if row is None:
        raise HTTPException(404, "AutoPilot campaign not found.")
    row.enabled = body.enabled
    row.next_run_at = _now() if body.enabled else None
    db.commit()
    return _campaign_out(row)


async def _start(row: AutoPilotCampaign, db: Session, *, force: bool = False):
    config = json.loads(row.config_json)
    run_number = db.scalar(select(func.count(AutoPilotRun.id)).where(AutoPilotRun.campaign_id == row.id)) or 0
    target_index = run_number % len(config["targets"])
    target = dict(config["targets"][target_index])
    run = AutoPilotRun(campaign_id=row.id, status="starting", started_at=_now(), error="")
    db.add(run)
    db.commit()
    try:
        release = _release()
        if not force and config.get("seen_releases", {}).get(str(target_index)) == release:
            run.status, run.finished_at = "skipped", _now()
            run.error = f"Target already scanned in Overture release {release}; waiting for new data."
            db.commit()
            return run
        target["approve_estimate"] = True
        target["name"] = f"AutoPilot: {row.name} · {target['category']}"
        bulk = await create_overture_campaign(Search(**target), {"username": row.created_by, "role": "owner"}, db)
        run.bulk_campaign_id, run.status = bulk["id"], "discovering"
        config.setdefault("seen_releases", {})[str(target_index)] = release
        row.config_json, row.last_release, row.last_run_at, row.error = json.dumps(config), release, _now(), ""
        db.commit()
        return run
    except Exception as exc:
        run.status, run.error, run.finished_at = "failed", str(getattr(exc, "detail", "AutoPilot could not start provider discovery."))[:1000], _now()
        row.error = run.error
        db.commit()
        return run


@router.post("/campaigns/{campaign_id}/run")
async def run_now(campaign_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(AutoPilotCampaign, campaign_id)
    if row is None:
        raise HTTPException(404, "AutoPilot campaign not found.")
    active = db.scalar(select(AutoPilotRun.id).where(AutoPilotRun.campaign_id == campaign_id,
                                                    AutoPilotRun.status.in_(["starting", "discovering", "qualifying"])))
    if active:
        raise HTTPException(409, "An AutoPilot run is already active.")
    return _out(await _start(row, db, force=True))


@router.get("/tick")
async def tick(authorization: str = Header(default=""), db: Session = Depends(get_db)):
    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(authorization, "Bearer " + secret):
        raise HTTPException(401, "Unauthorized scheduler request.")
    row = db.scalar(select(AutoPilotCampaign).where(AutoPilotCampaign.enabled.is_(True),
                                                   AutoPilotCampaign.next_run_at <= _now())
                    .order_by(AutoPilotCampaign.next_run_at).limit(1).with_for_update(skip_locked=True))
    if row is None:
        return {"processed": 0}
    row.next_run_at = _now() + timedelta(days=row.frequency_days)
    active = db.scalar(select(AutoPilotRun.id).where(AutoPilotRun.campaign_id == row.id,
                                                    AutoPilotRun.status.in_(["starting", "discovering", "qualifying"])))
    db.commit()
    if active:
        return {"processed": 0, "reason": "Previous run still active."}
    run = await _start(row, db)
    return {"processed": 1, "run": _out(run)}


def score_business(business: ImportedBusiness, target: dict, weights: dict):
    """Only present, licensed facts contribute; a missing website is not a proven absence."""
    site = {"listed": (0.4, "Website listed; suitability needs review"),
            "not_listed": (0.8, "No website listed by the source; verify independently"),
            "unknown": (0, "Website availability unknown")}.get(business.website_status, (0, "Website availability unknown"))
    contact_count = int(bool(business.phone)) + int(bool(business.email))
    contact = (contact_count / 2, "Phone and email available" if contact_count == 2 else
               "One business contact channel available" if contact_count == 1 else "No contact channel available")
    category = (business.category or "").casefold()
    target_category = target["category"].casefold()
    words = [word.rstrip("s") for word in re.findall(r"[a-z]{4,}", target_category)]
    matches = bool(category and any(word in category for word in words))
    industry = (1 if matches else 0, "Category overlaps target" if matches else "Category match requires review")
    geography = (1 if business.country and (business.city or business.state) else 0.5 if business.country else 0,
                 "Within selected provider boundary" if business.country else "Location incomplete")
    quality = ((int(bool(business.name)) * 5 + int(bool(business.address)) * 5 +
                int(bool(business.category)) * 3 + int(bool(business.source_metadata)) * 2) / 15,
               "Completeness of independently sourced fields")
    factors = {"website": site, "contact": contact, "industry": industry,
               "geography": geography, "quality": quality}
    reasons = [{"factor": key, "points": round(weights[key] * fraction), "maximum": weights[key], "reason": label}
               for key, (fraction, label) in factors.items()]
    score = min(100, sum(reason["points"] for reason in reasons))
    priority = "High Priority" if score >= 80 else "Medium Priority" if score >= 60 else "Research Required" if score >= 40 else "Low Priority"
    return score, priority, reasons


def _drafts(db: Session, business: ImportedBusiness, service: str):
    sender = db.get(BusinessSettings, 1)
    sender_name = sender.name.strip() if sender and sender.name.strip() else "Rayyaan Digital Studio"
    safe_name = business.name.strip() or "Business"
    values = {"company.name": safe_name, "company.city": business.city or "", "company.industry": business.category or "",
              "contact.first_name": safe_name + " Team", "service.name": service, "sender.company": sender_name}
    category = (business.category or "").lower()
    matched = next((term for term in ("dental", "salon", "restaurant", "interior", "hotel") if term in category), "")
    def render(channel):
        stmt = select(EmailTemplate).where(EmailTemplate.channel == channel)
        template = db.scalar(stmt.where(EmailTemplate.name.ilike(f"%{matched}%")).order_by(EmailTemplate.id).limit(1)) if matched else None
        if template is None:
            template = db.scalar(stmt.where(EmailTemplate.name.ilike("%Website Development Introduction%")))
        if template is None:
            return None
        source = (template.subject or "") + "\n" + template.body
        keys = set(re.findall(r"{{\s*([a-z]+\.[a-z_]+)\s*}}", source))
        if any(key not in values or (not values[key] and key != "company.city") for key in keys):
            return None
        def replace(text):
            return re.sub(r"{{\s*([a-z]+\.[a-z_]+)\s*}}", lambda m: values[m.group(1)], text)
        return replace(template.subject), replace(template.body)
    email = render("email")
    whatsapp = render("whatsapp")
    subject = email[0] if email else f"Website Development Opportunity for {safe_name}"
    body = email[1] if email else (f"Hello {safe_name} Team,\n\nI'm reaching out from {sender_name}. "
                                  f"We help businesses develop professional digital experiences. "
                                  f"Would you be interested in discussing {service.lower()} for {safe_name}?\n\nBest regards,\n{sender_name}")
    wa_body = whatsapp[1] if whatsapp else (f"Hello {safe_name} Team, this is {sender_name}. "
                                               f"Would you be open to discussing {service.lower()} for your business?")
    return subject[:255], body, wa_body


def _import_threshold(config):
    return {"disabled": 101, "high": 80, "medium_high": 60,
            "custom": config["minimum_score"]}[config["auto_import"]]


def qualify_batch(bulk_campaign_id: int) -> bool:
    """Process bounded candidate pages. Returns whether another queue delivery is needed."""
    with SessionLocal() as db:
        run = db.scalar(select(AutoPilotRun).where(AutoPilotRun.bulk_campaign_id == bulk_campaign_id))
        if run is None or run.status in {"completed", "failed", "skipped"}:
            return False
        bulk = db.get(BulkCampaign, bulk_campaign_id)
        if bulk is None or bulk.status in {"failed", "cancelled"}:
            run.status, run.error, run.finished_at = "failed", bulk.error if bulk else "Discovery job missing.", _now()
            db.commit()
            return False
        if bulk.status != "completed":
            return False
        campaign = db.get(AutoPilotCampaign, run.campaign_id)
        config = json.loads(campaign.config_json)
        target = config["targets"][(db.scalar(select(func.count(AutoPilotRun.id)).where(AutoPilotRun.campaign_id == campaign.id, AutoPilotRun.id <= run.id)) - 1) % len(config["targets"])]
        weights = _weights(db)
        rows = db.execute(select(BulkCandidate, ImportedBusiness).join(ImportedBusiness, BulkCandidate.business_id == ImportedBusiness.id)
                          .where(BulkCandidate.campaign_id == bulk_campaign_id, BulkCandidate.id > run.cursor_id)
                          .order_by(BulkCandidate.id).limit(50)).all()
        run.status, run.discovered = "qualifying", bulk.qualified
        if not rows:
            run.status, run.finished_at = "completed", _now()
            db.commit()
            return False
        day_start = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        imported_today = db.scalar(select(func.count(QualifiedLead.id)).where(QualifiedLead.campaign_id == campaign.id,
                                                                              QualifiedLead.auto_imported.is_(True),
                                                                              QualifiedLead.created_at >= day_start)) or 0
        for candidate, business in rows:
            lead = db.scalar(select(QualifiedLead).where(QualifiedLead.campaign_id == campaign.id,
                                                         QualifiedLead.business_id == business.id))
            if lead is None:
                score, priority, reasons = score_business(business, target, weights)
                excluded = any(term.casefold() in (business.category or "").casefold() for term in config["excluded_industries"] if term.strip())
                incomplete = (config["require_phone"] and not business.phone) or (config["require_email"] and not business.email)
                status = "excluded" if excluded else "incomplete" if incomplete else "review" if score >= config["minimum_score"] else "below_threshold"
                subject, body, wa_body = _drafts(db, business, config["service_name"])
                lead = QualifiedLead(campaign_id=campaign.id, run_id=run.id, business_id=business.id,
                                     company_id=business.company_id, auto_imported=False, score=score, priority=priority,
                                     reasons_json=json.dumps(reasons), service_name=config["service_name"],
                                     email_subject=subject, email_body=body, whatsapp_body=wa_body, status=status)
                db.add(lead)
                run.scored += 1
                run.high += int(priority == "High Priority")
                run.medium += int(priority == "Medium Priority")
                run.drafts += int(status == "review")
                db.flush()
            if business.company_id and not lead.company_id:
                lead.company_id = business.company_id
            if (lead.status == "review" and not lead.company_id and lead.score >= _import_threshold(config)
                    and imported_today < config["daily_import_cap"]):
                result = save_businesses(bulk_campaign_id, SaveBusinesses(ids=[business.id]),
                                         {"username": campaign.created_by, "role": "sales_manager"}, db)
                if result["items"][0].get("company_id"):
                    lead.company_id = result["items"][0]["company_id"]
                    lead.auto_imported = True
                    run.imported += 1
                    imported_today += 1
            run.cursor_id = candidate.id
            db.commit()
        if len(rows) < 50:
            run.status, run.finished_at = "completed", _now()
            db.commit()
        return len(rows) == 50


@router.get("/runs")
def runs(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_out(row) for row in db.scalars(select(AutoPilotRun).order_by(AutoPilotRun.id.desc()).limit(100))]


def _lead_out(lead: QualifiedLead, business: ImportedBusiness, *, last_contacted=None, reply_status="", email_consent=False):
    return {**_out(lead), "reasons": json.loads(lead.reasons_json), "last_contacted": last_contacted,
            "reply_status": reply_status, "email_consent": email_consent, "business": {
        "name": business.name, "phone": business.phone, "email": business.email, "whatsapp": business.whatsapp,
        "website_status": business.website_status, "category": business.category, "city": business.city,
        "source": business.source_metadata, "business_id": business.id}}


@router.get("/qualified")
def qualified(status: str = "review", limit: int = 50, offset: int = 0, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    limit = min(max(limit, 1), 100)
    stmt = select(QualifiedLead, ImportedBusiness).join(ImportedBusiness, QualifiedLead.business_id == ImportedBusiness.id)
    if status != "all":
        stmt = stmt.where(QualifiedLead.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(QualifiedLead.score.desc(), QualifiedLead.id.desc()).offset(offset).limit(limit)).all()
    company_ids = [lead.company_id for lead, _ in rows if lead.company_id]
    last_email = dict(db.execute(select(EmailMessage.company_id, func.max(EmailMessage.sent_at))
                                 .where(EmailMessage.company_id.in_(company_ids), EmailMessage.status == "sent")
                                 .group_by(EmailMessage.company_id)).all()) if company_ids else {}
    last_whatsapp = dict(db.execute(select(WhatsAppMessage.company_id, func.max(WhatsAppMessage.created_at))
                                    .where(WhatsAppMessage.company_id.in_(company_ids), WhatsAppMessage.direction == "outbound",
                                           WhatsAppMessage.status.in_(["submitted", "sent", "delivered", "read"]))
                                    .group_by(WhatsAppMessage.company_id)).all()) if company_ids else {}
    replies = {}
    if company_ids:
        for company_id, classification in db.execute(select(WhatsAppMessage.company_id, WhatsAppMessage.classification)
                                                      .where(WhatsAppMessage.company_id.in_(company_ids),
                                                             WhatsAppMessage.direction == "inbound")
                                                      .order_by(WhatsAppMessage.created_at.desc())):
            replies.setdefault(company_id, classification)
    email_consent = {company_id for company_id in db.scalars(select(Contact.company_id).where(
        Contact.company_id.in_(company_ids), Contact.email != "", Contact.consent.is_(True)))} if company_ids else set()
    items = []
    for lead, business in rows:
        dates = [date for date in (last_email.get(lead.company_id), last_whatsapp.get(lead.company_id)) if date]
        items.append(_lead_out(lead, business, last_contacted=max(dates) if dates else None,
                               reply_status=replies.get(lead.company_id, ""), email_consent=lead.company_id in email_consent))
    return {"total": total, "items": items}


class DraftPatch(BaseModel):
    email_subject: str | None = Field(default=None, max_length=255)
    email_body: str | None = Field(default=None, max_length=10000)
    whatsapp_body: str | None = Field(default=None, max_length=10000)
    status: Literal["review", "not_relevant"] | None = None


@router.patch("/qualified/{lead_id}")
def update_qualified(lead_id: int, body: DraftPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    lead = db.get(QualifiedLead, lead_id)
    if lead is None:
        raise HTTPException(404, "Qualified lead not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(lead, key, value)
    db.commit()
    return _lead_out(lead, db.get(ImportedBusiness, lead.business_id))


@router.post("/qualified/{lead_id}/import")
def import_qualified(lead_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    lead = db.get(QualifiedLead, lead_id)
    if lead is None:
        raise HTTPException(404, "Qualified lead not found.")
    run = db.get(AutoPilotRun, lead.run_id)
    result = save_businesses(run.bulk_campaign_id, SaveBusinesses(ids=[lead.business_id]), user, db)
    lead.company_id = result["items"][0].get("company_id")
    db.commit()
    return _lead_out(lead, db.get(ImportedBusiness, lead.business_id))


@router.post("/qualified/{lead_id}/send-email")
def send_qualified_email(lead_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    """Explicit human send; the existing Gmail sender enforces consent and rate limits."""
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    lead = db.get(QualifiedLead, lead_id)
    if lead is None or not lead.company_id:
        raise HTTPException(422, "Import this lead to CRM and verify its contact before sending.")
    contact = db.scalar(select(Contact).where(Contact.company_id == lead.company_id, Contact.email != "")
                        .order_by(Contact.id).limit(1))
    if not contact:
        raise HTTPException(422, "No business email is recorded for this CRM company.")
    from .communications import SendIn, send_email
    return send_email(SendIn(contact_id=contact.id, subject=lead.email_subject, body=lead.email_body), user, db)


@router.get("/dashboard")
def dashboard(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    day_start = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    recent_runs = list(db.scalars(select(AutoPilotRun).where(AutoPilotRun.started_at >= day_start)))
    bulk_ids = [row.bulk_campaign_id for row in recent_runs if row.bulk_campaign_id]
    return {"discovered_today": sum(row.discovered for row in recent_runs),
            "duplicates_removed": (db.scalar(select(func.coalesce(func.sum(BulkCampaign.duplicates), 0))
                                             .where(BulkCampaign.id.in_(bulk_ids))) or 0) if bulk_ids else 0,
            "high_priority": sum(row.high for row in recent_runs), "medium_priority": sum(row.medium for row in recent_runs),
            "automatically_imported": sum(row.imported for row in recent_runs),
            "proposals_prepared": sum(row.drafts for row in recent_runs),
            "awaiting_review": db.scalar(select(func.count(QualifiedLead.id)).where(QualifiedLead.status == "review")) or 0,
            "emails_sent": db.scalar(select(func.count(EmailMessage.id)).where(EmailMessage.status == "sent",
                                                                           EmailMessage.sent_at >= day_start)) or 0,
            "whatsapp_replies_received": db.scalar(select(func.count(WhatsAppMessage.id)).where(
                WhatsAppMessage.direction == "inbound", WhatsAppMessage.created_at >= day_start)) or 0,
            "follow_ups_due": db.scalar(select(func.count(CRMTask.id)).where(CRMTask.completed.is_(False),
                                                                             CRMTask.due_at <= _now())) or 0,
            "active_campaigns": db.scalar(select(func.count(AutoPilotCampaign.id)).where(AutoPilotCampaign.enabled.is_(True))) or 0}
