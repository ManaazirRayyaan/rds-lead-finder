"""One permission-aware import entry point for Places IDs and licensed catalogs."""
import hashlib
import json
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .bulk import SaveBusinesses, _result_stmt, _save_businesses, _visible_campaign
from .config import get_settings
from .crm import _allow, actor, link_saved_place
from .db import SessionLocal, get_db
from .models import BulkCandidate, Company, CRMImportJob, CRMUser, ImportDataset, ImportedBusiness, Lead

router = APIRouter(prefix="/api/crm/leads", tags=["CRM import"])


class BulkImportIn(BaseModel):
    source: Literal["places", "saved", "bulk"]
    place_ids: list[str] = Field(default_factory=list, max_length=5000)
    business_ids: list[int] = Field(default_factory=list, max_length=5000)
    all_matching: bool = False
    q: str = Field(default="", max_length=200)
    website_status: Literal["all", "listed", "not_listed", "unknown"] = "all"
    campaign_id: int | None = None
    selection_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_selection(self):
        if self.source == "bulk" and not self.campaign_id:
            raise ValueError("Choose a bulk discovery campaign.")
        if self.source == "places" and (self.all_matching or not self.place_ids):
            raise ValueError("Select Place IDs returned by the current search.")
        if not self.all_matching and not (self.place_ids if self.source != "bulk" else self.business_ids):
            raise ValueError("Select at least one lead.")
        return self


def _saved_query(q: str, user: dict):
    stmt = select(Lead).outerjoin(Company, Lead.company_id == Company.id)
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    if q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Lead.notes.ilike(needle), Company.name.ilike(needle),
                             Company.email.ilike(needle), Company.city.ilike(needle),
                             Company.tags.ilike(needle), Lead.place_id.ilike(needle)))
    return stmt


def _targets(body: BulkImportIn, user: dict, db: Session):
    if body.source == "places":
        ids = list(dict.fromkeys(p.strip() for p in body.place_ids if p.strip()))
        if len(ids) != len(body.place_ids) and not ids:
            raise HTTPException(422, "No valid Place IDs selected.")
        return ids
    if body.source == "saved":
        stmt = _saved_query(body.q if body.all_matching else "", user)
        if not body.all_matching:
            stmt = stmt.where(Lead.place_id.in_(body.place_ids))
        ids = list(db.scalars(stmt.with_only_columns(Lead.place_id).order_by(None)))
        if not body.all_matching and set(ids) != set(body.place_ids):
            raise HTTPException(404, "Some selected saved leads are unavailable.")
        return ids
    _visible_campaign(db, body.campaign_id, user)
    if body.all_matching:
        return list(db.scalars(_result_stmt(body.campaign_id, body.q, website_status=body.website_status)
                               .with_only_columns(ImportedBusiness.id).order_by(None)))
    ids = list(dict.fromkeys(body.business_ids))
    found = set(db.scalars(select(BulkCandidate.business_id).where(BulkCandidate.campaign_id == body.campaign_id,
                                                                 BulkCandidate.business_id.in_(ids))))
    if found != set(ids):
        raise HTTPException(404, "Some selected businesses are unavailable in this campaign.")
    return ids


def _preview(body: BulkImportIn, ids: list, user: dict, db: Session):
    if body.source != "bulk":
        companies = {place_id: (company_id, assigned_to) for place_id, company_id, assigned_to in db.execute(
            select(Company.place_id, Company.id, Company.assigned_to).where(Company.place_id.in_(ids), Company.crm_saved.is_(True)))}
        already = sum(pid in companies and (user["role"] != "sales_executive" or companies[pid][1] == user["username"]) for pid in ids)
        return {"total": len(ids), "selection_digest": _digest(body, ids), "new": len(ids) - already, "existing": already,
                "without_contact": len(ids), "restricted": len(ids),
                "note": "Google Place IDs only are stored. Live listing names and contact details are not copied to CRM."}
    rows = db.execute(select(ImportedBusiness, ImportDataset).join(ImportDataset, ImportedBusiness.dataset_id == ImportDataset.id)
                      .where(ImportedBusiness.id.in_(ids))).all()
    place_ids = [business.place_id for business, _ in rows if business.place_id]
    by_place = set(db.scalars(select(Company.place_id).where(Company.place_id.in_(place_ids),
                                                            Company.crm_saved.is_(True)))) if place_ids else set()
    names = list({business.name.lower() for business, _ in rows if business.address})
    address_keys = {(name.lower(), address.lower(), city.lower(), country.lower())
                    for name, address, city, country in db.execute(
                        select(Company.name, Company.address, Company.city, Company.country)
                        .where(func.lower(Company.name).in_(names), Company.crm_saved.is_(True)))} if names else set()
    existing = sum(bool(b.company_id or (b.place_id and b.place_id in by_place) or
                        (b.address and (b.name.lower(), b.address.lower(), b.city.lower(), b.country.lower()) in address_keys))
                   for b, _ in rows)
    return {"total": len(ids), "selection_digest": _digest(body, ids), "new": len(ids) - existing, "existing": existing,
            "without_contact": sum(not (b.phone or b.email or b.whatsapp) for b, _ in rows),
            "restricted": sum(not (d.storage_permitted and d.export_permitted) for _, d in rows),
            "note": "Only fields from storage-permitted independent sources are saved. Phone numbers do not imply messaging consent."}


def _digest(body: BulkImportIn, ids: list):
    data = "\n".join([body.source, str(body.campaign_id or ""), *sorted(str(item) for item in ids)])
    return hashlib.sha256(data.encode()).hexdigest()


@router.post("/bulk-import/preview")
def preview_import(body: BulkImportIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    ids = _targets(body, user, db)
    if not ids:
        raise HTTPException(422, "No matching leads to import.")
    return _preview(body, ids, user, db)


@router.post("/bulk-import")
def bulk_import(body: BulkImportIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    return _bulk_import(body, user, db)


def _bulk_import(body: BulkImportIn, user: dict, db: Session, *, commit: bool = True):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    ids = _targets(body, user, db)
    if not ids:
        raise HTTPException(422, "No matching leads to import.")
    if body.selection_digest and body.selection_digest != _digest(body, ids):
        raise HTTPException(409, "The matching lead set changed since preview. Review the selection again.")
    if len(ids) > 500:
        raise HTTPException(422, "A single import is limited to 500 leads. Narrow the filter or import in batches.")
    if body.source == "bulk":
        aggregate = {"items": [], "created": 0, "existing": 0, "errors": 0}
        for start in range(0, len(ids), 100):
            result = _save_businesses(body.campaign_id, SaveBusinesses(ids=ids[start:start + 100]), user, db, commit=commit)
            aggregate["items"].extend(result["items"])
            for key in ("created", "existing", "errors"):
                aggregate[key] += result[key]
        return aggregate
    companies = dict(db.execute(select(Company.place_id, Company.id).where(Company.place_id.in_(ids), Company.crm_saved.is_(True))).all())
    items = []
    for pid in ids:
        try:
            _, company, _, _ = link_saved_place(db, pid, user)
            items.append({"id": pid, "status": "existing" if pid in companies else "created", "company_id": company.id})
        except HTTPException as exc:
            items.append({"id": pid, "status": "error", "detail": str(exc.detail)})
    if commit:
        db.commit()
    else:
        db.flush()
    return {"items": items, "created": sum(i["status"] == "created" for i in items),
            "existing": sum(i["status"] == "existing" for i in items),
            "errors": sum(i["status"] == "error" for i in items)}


class BulkImportJobIn(BulkImportIn):
    idempotency_key: str = Field(min_length=8, max_length=100)


def _job_out(row: CRMImportJob):
    return {"id": row.id, "status": row.status, "total": row.total, "created": row.created,
            "existing": row.existing, "errors": row.errors, "pending": max(0, row.total - row.cursor),
            "failed_count": len(json.loads(row.failed_ids_json)), "error": row.error}


async def _enqueue_import(job_id: int, cursor: int):
    from vercel.queue import send
    await send("rds-crm-import", {"job_id": job_id}, idempotency_key=f"crm-import-{job_id}-{cursor}")


@router.post("/bulk-import/jobs", status_code=201)
async def create_import_job(body: BulkImportJobIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    ids = _targets(body, user, db)
    if not ids:
        raise HTTPException(422, "No matching leads to import.")
    if body.selection_digest and body.selection_digest != _digest(body, ids):
        raise HTTPException(409, "The matching lead set changed since preview. Review the selection again.")
    if len(ids) > 5000:
        raise HTTPException(422, "A background import is limited to 5,000 leads. Narrow the filter.")
    existing = db.scalar(select(CRMImportJob).where(CRMImportJob.idempotency_key == body.idempotency_key))
    if existing:
        if existing.owner != user["username"] or existing.source != body.source or existing.ids_json != json.dumps(ids):
            raise HTTPException(409, "This idempotency key belongs to another import.")
        return _job_out(existing)
    job = CRMImportJob(idempotency_key=body.idempotency_key, owner=user["username"], source=body.source,
                       campaign_id=body.campaign_id, ids_json=json.dumps(ids), failed_ids_json="[]",
                       total=len(ids), status="queued", created=0, existing=0, errors=0, cursor=0, error="")
    db.add(job)
    db.commit()
    try:
        await _enqueue_import(job.id, 0)
    except Exception as exc:
        job.status, job.error = "failed", "Queue submission failed. Check Vercel Queues configuration."
        db.commit()
        raise HTTPException(503, job.error) from exc
    return _job_out(job)


@router.get("/bulk-import/jobs/{job_id}")
def import_job(job_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = db.get(CRMImportJob, job_id)
    if not row or (row.owner != user["username"] and user["role"] != "owner"):
        raise HTTPException(404, "Import job not found.")
    return _job_out(row)


@router.get("/bulk-import/jobs/{job_id}/results")
def import_job_results(job_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = db.get(CRMImportJob, job_id)
    if not row or (row.owner != user["username"] and user["role"] != "owner"):
        raise HTTPException(404, "Import job not found.")
    ids = json.loads(row.ids_json)
    if row.source == "bulk":
        companies = dict(db.execute(select(ImportedBusiness.id, ImportedBusiness.company_id)
                                    .where(ImportedBusiness.id.in_(ids), ImportedBusiness.company_id.is_not(None))).all())
    else:
        companies = dict(db.execute(select(Company.place_id, Company.id)
                                    .where(Company.place_id.in_(ids), Company.crm_saved.is_(True))).all())
    return {**_job_out(row), "items": [{"id": item, "company_id": companies[item]} for item in ids if item in companies]}


def process_import_job(job_id: int) -> bool:
    """One atomic 25-record checkpoint. At-least-once delivery cannot duplicate totals."""
    with SessionLocal() as db:
        row = db.scalar(select(CRMImportJob).where(CRMImportJob.id == job_id).with_for_update(skip_locked=True))
        if not row or row.status not in {"queued", "running"}:
            return False
        if row.owner == get_settings().admin_username.strip():
            user = {"username": row.owner, "role": "owner"}
        else:
            account = db.scalar(select(CRMUser).where(CRMUser.username == row.owner, CRMUser.active.is_(True)))
            if not account or account.role not in {"owner", "sales_manager", "sales_executive"}:
                row.status, row.error = "failed", "Import owner is no longer an active sales user."
                db.commit()
                return False
            user = {"username": row.owner, "role": account.role}
        ids = json.loads(row.ids_json)
        chunk = ids[row.cursor:row.cursor + 25]
        if not chunk:
            row.status = "completed"
            db.commit()
            return False
        row.status = "running"
        body = BulkImportIn(source=row.source, campaign_id=row.campaign_id,
                            business_ids=chunk if row.source == "bulk" else [],
                            place_ids=chunk if row.source != "bulk" else [])
        result = _bulk_import(body, user, db, commit=False)
        row.created += result["created"]
        row.existing += result["existing"]
        row.errors += result["errors"]
        failed = json.loads(row.failed_ids_json)
        failed.extend(item["id"] for item in result["items"] if item["status"] == "error")
        row.failed_ids_json = json.dumps(failed)
        row.cursor += len(chunk)
        more = row.cursor < row.total
        row.status = "queued" if more else "completed"
        db.commit()
        return more


def mark_import_failed(job_id: int):
    with SessionLocal() as db:
        row = db.get(CRMImportJob, job_id)
        if row and row.status in {"queued", "running"}:
            row.status = "failed"
            row.error = "Import processing failed after five attempts. Review this job and retry."
            db.commit()


@router.post("/bulk-import/jobs/{job_id}/retry", status_code=201)
async def retry_import_job(job_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = db.get(CRMImportJob, job_id)
    if not row or (row.owner != user["username"] and user["role"] != "owner"):
        raise HTTPException(404, "Import job not found.")
    if row.status not in {"completed", "failed"}:
        raise HTTPException(409, "Wait for the current import to finish.")
    failed = json.loads(row.failed_ids_json)
    if row.status == "failed":
        failed = list(dict.fromkeys(failed + json.loads(row.ids_json)[row.cursor:]))
    if not failed:
        raise HTTPException(409, "No failed or pending records to retry.")
    retry = CRMImportJob(idempotency_key=str(uuid.uuid4()), owner=user["username"], source=row.source,
                         campaign_id=row.campaign_id, ids_json=json.dumps(failed), failed_ids_json="[]",
                         total=len(failed), status="queued", created=0, existing=0, errors=0, cursor=0, error="")
    db.add(retry)
    db.commit()
    try:
        await _enqueue_import(retry.id, 0)
    except Exception as exc:
        retry.status, retry.error = "failed", "Queue submission failed. Check Vercel Queues configuration."
        db.commit()
        raise HTTPException(503, retry.error) from exc
    return _job_out(retry)
