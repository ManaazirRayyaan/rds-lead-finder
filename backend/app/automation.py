"""Budgeted Places discovery into a human review queue; never sends outreach."""
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .crm import _allow, _out, actor, link_saved_place
from .db import get_db
from .models import Company, CRMUser, DiscoveredProspect, DiscoveryCampaign, DiscoveryRun, Lead, WhatsAppMessage
from .places import PlacesError
from .schemas import SearchRequest

router = APIRouter(prefix="/api/crm/automation")


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    search: SearchRequest
    service_name: str = Field(default="", max_length=150)
    assigned_to: str = Field(default="", max_length=100)
    mode: Literal["manual", "approval"] = "manual"
    max_api_requests: int = Field(default=1, ge=1, le=3)
    max_qualifying_leads: int = Field(default=20, ge=1, le=60)
    frequency_hours: int = Field(default=24, ge=24, le=720)


class StateIn(BaseModel):
    enabled: bool


class ProspectAction(BaseModel):
    action: Literal["save", "approve", "not_relevant"]


def _campaign_out(row: DiscoveryCampaign) -> dict:
    return {**_out(row), "search": json.loads(row.filters_json)}


@router.get("/campaigns")
def campaigns(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_campaign_out(r) for r in db.scalars(select(DiscoveryCampaign).order_by(DiscoveryCampaign.created_at.desc()))]


@router.post("/campaigns", status_code=201)
def create_campaign(body: CampaignIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    if body.search.radius_m or body.search.page_token or body.search.center_lat is not None:
        raise HTTPException(422, "Scheduled discovery currently supports location text only, without radius or pagination tokens.")
    assignee = body.assigned_to.strip()
    if assignee and assignee != get_settings().admin_username.strip() and not db.scalar(select(CRMUser.id).where(CRMUser.username == assignee, CRMUser.active.is_(True))):
        raise HTTPException(422, "Assigned team member must be an active CRM user.")
    filters = body.search.model_dump(exclude={"max_pages", "page_token", "center_lat", "center_lng", "radius_m"})
    row = DiscoveryCampaign(name=body.name.strip(), filters_json=json.dumps(filters), service_name=body.service_name.strip(), assigned_to=assignee, mode=body.mode, max_api_requests=body.max_api_requests, max_qualifying_leads=body.max_qualifying_leads, frequency_hours=body.frequency_hours, enabled=False)
    db.add(row)
    db.commit()
    return _campaign_out(row)


@router.patch("/campaigns/{campaign_id}/state")
def campaign_state(campaign_id: int, body: StateIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(DiscoveryCampaign, campaign_id)
    if not row:
        raise HTTPException(404, "Campaign not found.")
    row.enabled = body.enabled
    row.next_run_at = datetime.now(timezone.utc) if body.enabled else None
    db.commit()
    return _campaign_out(row)


async def _run(row: DiscoveryCampaign, request: Request, db: Session) -> DiscoveryRun:
    now = datetime.now(timezone.utc)
    run = DiscoveryRun(campaign_id=row.id, status="running", started_at=now)
    db.add(run)
    row.last_run_at = now
    row.next_run_at = now + timedelta(hours=row.frequency_hours) if row.enabled else None
    db.commit()
    try:
        filters = json.loads(row.filters_json)
        results = await request.app.state.places.search(**filters, max_pages=row.max_api_requests)
        run.api_requests = results["pages_fetched"]
        run.examined = len(results["candidate_place_ids"])
        for item in results["results"]:
            if run.qualified >= row.max_qualifying_leads:
                break
            place_id = item["place_id"]
            if db.scalar(select(Lead.id).where(Lead.place_id == place_id)) or db.scalar(select(Company.id).where(Company.place_id == place_id)) or db.scalar(select(DiscoveredProspect.id).where(DiscoveredProspect.place_id == place_id)):
                continue
            db.add(DiscoveredProspect(campaign_id=row.id, place_id=place_id, assigned_to=row.assigned_to))
            run.qualified += 1
        run.status = "completed"
    except PlacesError as exc:
        run.status = "failed"
        run.error = exc.message[:1000]
    except Exception:
        run.status = "failed"
        run.error = "Discovery failed; inspect server logs."
        raise
    finally:
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
    return run


@router.post("/campaigns/{campaign_id}/run")
async def run_campaign(campaign_id: int, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(DiscoveryCampaign, campaign_id)
    if not row:
        raise HTTPException(404, "Campaign not found.")
    return _out(await _run(row, request, db))


@router.get("/tick")
async def tick(request: Request, authorization: str = Header(default=""), db: Session = Depends(get_db)):
    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(authorization, "Bearer " + secret):
        raise HTTPException(401, "Unauthorized scheduler request.")
    completed = []
    for _ in range(3):
        now = datetime.now(timezone.utc)
        stmt = select(DiscoveryCampaign).where(DiscoveryCampaign.enabled.is_(True), DiscoveryCampaign.next_run_at <= now).order_by(DiscoveryCampaign.next_run_at).limit(1).with_for_update(skip_locked=True)
        row = db.scalar(stmt)
        if not row:
            break
        # Reserve the next slot while holding the row lock, then release it
        # before making an external API call. Replayed cron invocations cannot
        # double-run the same campaign.
        row.next_run_at = now + timedelta(hours=row.frequency_hours)
        db.commit()
        completed.append(_out(await _run(row, request, db)))
    return {"processed": len(completed), "runs": completed}


@router.get("/runs")
def runs(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_out(r) for r in db.scalars(select(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(100))]


@router.get("/prospects")
def prospects(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_out(r) for r in db.scalars(select(DiscoveredProspect).where(DiscoveredProspect.status == "review").order_by(DiscoveredProspect.discovered_at.desc()).limit(100))]


@router.get("/prospects/{prospect_id}/live")
async def prospect_live(prospect_id: int, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = db.get(DiscoveredProspect, prospect_id)
    if not row:
        raise HTTPException(404, "Prospect not found.")
    return {"prospect": _out(row), "place": await request.app.state.places.details(row.place_id)}


@router.post("/prospects/{prospect_id}/action")
def prospect_action(prospect_id: int, body: ProspectAction, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(DiscoveredProspect, prospect_id)
    if not row:
        raise HTTPException(404, "Prospect not found.")
    if row.status != "review":
        raise HTTPException(409, "Prospect has already been reviewed.")
    if body.action in {"save", "approve"}:
        lead, company, contact, _ = link_saved_place(db, row.place_id, user)
        if row.assigned_to:
            company.assigned_to = row.assigned_to
            if contact:
                contact.assigned_to = row.assigned_to
        row.status = "approved" if body.action == "approve" else "saved"
        result = {"lead_id": lead.id, "company_id": company.id, "contact_id": contact.id if contact else None}
    else:
        row.status = "not_relevant"
        result = {}
    db.commit()
    return {"status": row.status, **result}


@router.get("/dashboard")
def dashboard(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return {
        "active_campaigns": db.scalar(select(func.count(DiscoveryCampaign.id)).where(DiscoveryCampaign.enabled.is_(True))) or 0,
        "leads_discovered": db.scalar(select(func.count(DiscoveredProspect.id))) or 0,
        "awaiting_review": db.scalar(select(func.count(DiscoveredProspect.id)).where(DiscoveredProspect.status == "review")) or 0,
        "approved_prospects": db.scalar(select(func.count(DiscoveredProspect.id)).where(DiscoveredProspect.status == "approved")) or 0,
        "whatsapp_submitted": db.scalar(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "outbound")) or 0,
        "whatsapp_delivered": db.scalar(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.status.in_(["delivered", "read"]))) or 0,
        "replies_received": db.scalar(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "inbound")) or 0,
        "failed_runs": db.scalar(select(func.count(DiscoveryRun.id)).where(DiscoveryRun.status == "failed")) or 0,
        "api_requests_recorded": db.scalar(select(func.coalesce(func.sum(DiscoveryRun.api_requests), 0))) or 0,
        "cost_estimate_available": False,
    }
