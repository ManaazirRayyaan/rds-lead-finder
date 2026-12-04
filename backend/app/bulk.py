"""Import-owned business catalog and dataset-scoped bulk discovery.

No Google content is ingested here. Uploaders attest their independent rights;
the original source and its permissions remain attached to every record.
"""
import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from itertools import islice
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from openpyxl import load_workbook
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .business_details import EnrichmentResult, apply_authorized_enrichment, independent_source
from .crm import _allow, actor
from .db import SessionLocal, get_db
from .models import BulkCampaign, BulkCandidate, Company, Contact, ImportDataset, ImportedBusiness

router = APIRouter(prefix="/api/bulk", tags=["bulk discovery"])
MAX_UPLOAD_BYTES = 4_000_000
MAX_IMPORT_ROWS = 20_000
BATCH_SIZE = 250

FIELDS = {
    "name": ("business name", "name", "company name"),
    "phone": ("contact number", "business phone number", "phone", "phone number"),
    "email": ("email", "business email"),
    "whatsapp": ("whatsapp number", "whatsapp"),
    "website": ("website url", "website"),
    "website_status": ("website status",),
    "category": ("business category", "category", "industry"),
    "city": ("city",),
    "state": ("state", "state / region", "province"),
    "country": ("country",),
    "district": ("district", "county"),
    "address": ("full address", "street address", "address"),
    "rating": ("rating", "rating (independent source)"),
    "reviews_count": ("reviews count", "reviews count (independent source)", "review count"),
    "operating_status": ("business status", "business operating status", "operating status"),
    "place_id": ("google place id", "place id"),
    "whatsapp_verified": ("whatsapp verified",),
}
HEADER_TO_FIELD = {alias: field for field, aliases in FIELDS.items() for alias in aliases}
FIELD_LIMITS = {"name": 255, "phone": 100, "email": 255, "whatsapp": 100, "website": 500,
                "category": 150, "city": 100, "state": 100, "country": 100, "district": 100,
                "address": 4000, "place_id": 255}


def _now():
    return datetime.now(timezone.utc)


def _clean(value) -> str:
    return str(value if value is not None else "").strip()


def _read_rows(content: bytes, filename: str):
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Choose a nonempty CSV/XLSX file below 4 MB.")
    if filename.lower().endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "CSV must be UTF-8 encoded.") from exc
        rows = list(islice(csv.reader(io.StringIO(text)), MAX_IMPORT_ROWS + 2))
    elif filename.lower().endswith(".xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 50_000_000:
                    raise HTTPException(413, "The workbook expands beyond the 50 MB safety limit.")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            rows = list(islice(workbook.active.iter_rows(values_only=True), MAX_IMPORT_ROWS + 2))
            workbook.close()
        except (zipfile.BadZipFile, ValueError, KeyError) as exc:
            raise HTTPException(422, "Invalid XLSX workbook.") from exc
    else:
        raise HTTPException(422, "Only .csv and .xlsx files are supported.")
    if not rows or len(rows) < 2 or len(rows) - 1 > MAX_IMPORT_ROWS:
        raise HTTPException(422, f"Provide a header and 1–{MAX_IMPORT_ROWS:,} data rows.")
    if len(rows[0]) > 80:
        raise HTTPException(422, "The file has too many columns.")
    headers = [HEADER_TO_FIELD.get(_clean(value).lower()) for value in rows[0]]
    if "name" not in headers or "country" not in headers:
        raise HTTPException(422, "Include Business Name and Country columns. Other supported headers are shown in the import guide.")
    if len([field for field in headers if field]) != len(set(field for field in headers if field)):
        raise HTTPException(422, "The file contains duplicate business columns.")
    for row_number, values in enumerate(rows[1:], start=2):
        if not any(_clean(v) for v in values):
            continue
        record = {field: _clean(values[index] if index < len(values) else "") for index, field in enumerate(headers) if field}
        for field, limit in FIELD_LIMITS.items():
            if len(record.get(field, "")) > limit:
                raise HTTPException(422, f"Row {row_number}: {field} exceeds {limit} characters.")
        if not record.get("name") or not record.get("country"):
            raise HTTPException(422, f"Row {row_number}: Business Name and Country are required.")
        yield row_number, record


def _numeric(record: dict, row_number: int):
    rating, reviews = None, None
    try:
        if record.get("rating"):
            rating = Decimal(record["rating"])
            if not rating.is_finite() or rating < 0 or rating > 5 or rating.as_tuple().exponent < -1:
                raise ValueError()
        if record.get("reviews_count"):
            reviews = int(record["reviews_count"])
            if reviews < 0:
                raise ValueError()
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(422, f"Row {row_number}: invalid rating or reviews count.") from exc
    return rating, reviews


def _identity(record: dict, row_number: int, dataset_id: int) -> str:
    norm = lambda value: re.sub(r"[^a-z0-9]+", "", value.casefold())
    name = norm(record["name"])
    geography = "/".join(norm(record.get(field, "")) for field in ("city", "state", "country"))
    place_id = record.get("place_id", "")
    address = norm(record.get("address", ""))
    phone = norm(record.get("phone", ""))
    domain = urlsplit(record.get("website", "")).hostname or ""
    if place_id:
        raw = f"place:{place_id}"
    elif address and geography:
        raw = f"address:{name}:{address}:{geography}"
    elif phone and geography:
        raw = f"phone:{name}:{phone}:{geography}"
    elif domain and geography:
        raw = f"site:{name}:{norm(domain)}:{geography}"
    else:
        raw = f"unmatched:{dataset_id}:{row_number}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _website_status(record):
    raw = record.get("website_status", "").lower().replace(" ", "_")
    if record.get("website"):
        return "listed"
    if raw in {"not_listed", "no_website_listed", "no_website", "none"}:
        return "not_listed"
    return "unknown"


def _operating_status(record):
    raw = record.get("operating_status", "").lower().replace(" ", "_")
    return {"open": "operational", "operational": "operational", "temporarily_closed": "temporarily_closed",
            "closed_temporarily": "temporarily_closed", "permanently_closed": "permanently_closed",
            "closed_permanently": "permanently_closed"}.get(raw, "unknown")


def _dataset_out(row: ImportDataset):
    return {"id": row.id, "name": row.name, "source_label": row.source_label,
            "provider": row.provider, "provider_release": row.provider_release,
            "records_count": row.records_count, "storage_permitted": row.storage_permitted,
            "export_permitted": row.export_permitted, "outreach_permitted": row.outreach_permitted,
            "imported_by": row.imported_by, "created_at": row.created_at}


@router.get("/providers")
def providers(user: dict = Depends(actor)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [{"id": "overture", "name": "Overture Places", "configured": True,
             "storage": True, "export": True, "external_api_fee": 0,
             "supported_fields": ["name", "category", "phone", "email", "website", "address", "coordinates", "operating_status"],
             "unsupported_fields": ["rating", "reviews_count"],
             "coverage": "Global Places release; coverage and field completeness vary by location"},
            {"id": "authorized_import", "name": "Authorized CSV/XLSX imports", "configured": True,
             "storage": True, "export": True, "external_api_requests": 0,
             "supported_fields": sorted(FIELDS), "coverage": "Only rows supplied in your imported files"},
            {"id": "google_places", "name": "Google Places", "configured": False,
             "storage": False, "export": False, "external_api_requests": None,
             "supported_fields": ["place_id"], "coverage": "Live display in Find Leads only"}]


@router.get("/datasets")
def datasets(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return [_dataset_out(row) for row in db.scalars(select(ImportDataset).order_by(ImportDataset.id.desc()))]


@router.post("/datasets", status_code=201)
async def import_dataset(request: Request, name: str = Query(min_length=2, max_length=150),
                         source: str = Query(min_length=3, max_length=255),
                         rights_statement: str = Query(min_length=12, max_length=1000),
                         filename: str = Query(max_length=180),
                         storage_permitted: bool = Query(), export_permitted: bool = Query(),
                         user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    if not storage_permitted or not export_permitted or not independent_source(source):
        raise HTTPException(422, "Confirm independent storage/export rights and name a non-Google source.")
    content = await request.body()
    records = list(_read_rows(content, filename))
    if not records:
        raise HTTPException(422, "No business rows found.")
    dataset = ImportDataset(name=name.strip(), source_label=source.strip(), imported_by=user["username"],
                            rights_statement=rights_statement.strip(), storage_permitted=True,
                            export_permitted=True, outreach_permitted=False, records_count=0, created_at=_now())
    db.add(dataset)
    db.flush()
    seen = set()
    duplicates = 0
    for row_number, record in records:
        rating, reviews = _numeric(record, row_number)
        key = _identity(record, row_number, dataset.id)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        verified = record.get("whatsapp_verified", "").lower() in {"true", "yes", "1"}
        db.add(ImportedBusiness(dataset_id=dataset.id, source_row=row_number, identity_key=key,
                                name=record["name"], phone=record.get("phone", ""), email=record.get("email", ""),
                                whatsapp=record.get("whatsapp", "") if verified else "",
                                website=record.get("website", ""), website_status=_website_status(record),
                                category=record.get("category", ""), city=record.get("city", ""),
                                state=record.get("state", ""), country=record["country"],
                                district=record.get("district", ""), address=record.get("address", ""),
                                rating=rating, reviews_count=reviews, operating_status=_operating_status(record),
                                place_id=record.get("place_id", ""), created_at=_now()))
        dataset.records_count += 1
    db.commit()
    return {**_dataset_out(dataset), "duplicates_skipped": duplicates,
            "note": "Rights were declared by the uploader; RDS has not independently verified the source licence. Imported WhatsApp numbers require a Verified column and still do not establish messaging consent."}


@router.get("/datasets/{dataset_id}/geography")
def dataset_geography(dataset_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    if not db.get(ImportDataset, dataset_id):
        raise HTTPException(404, "Dataset not found.")
    rows = db.execute(select(ImportedBusiness.country, ImportedBusiness.state, ImportedBusiness.district,
                             ImportedBusiness.city, func.count(ImportedBusiness.id))
                      .where(ImportedBusiness.dataset_id == dataset_id)
                      .group_by(ImportedBusiness.country, ImportedBusiness.state, ImportedBusiness.district,
                                ImportedBusiness.city).order_by(ImportedBusiness.country, ImportedBusiness.state,
                                                                ImportedBusiness.district, ImportedBusiness.city)).all()
    return [{"country": c, "state": s, "district": d, "city": city, "count": count} for c, s, d, city, count in rows]


class BulkFilters(BaseModel):
    keyword: str = Field(default="", max_length=120)
    categories: list[str] = Field(default_factory=list, max_length=20)
    country: str = Field(default="", max_length=100)
    state: str = Field(default="", max_length=100)
    district: str = Field(default="", max_length=100)
    cities: list[str] = Field(default_factory=list, max_length=100)
    excluded_cities: list[str] = Field(default_factory=list, max_length=100)
    website_status: str = Field(default="all", pattern="^(all|listed|not_listed|unknown)$")
    business_status: str = Field(default="operational_only", pattern="^(operational_only|include_temporary|all)$")
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_rating: float | None = Field(default=None, ge=0, le=5)
    min_reviews: int | None = Field(default=None, ge=0)
    max_reviews: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def valid(self):
        if self.state and not self.country:
            raise ValueError("Select a country with a state.")
        if self.district and not self.state:
            raise ValueError("Select a state with a district.")
        if self.min_rating is not None and self.max_rating is not None and self.min_rating > self.max_rating:
            raise ValueError("Minimum rating exceeds maximum rating.")
        if self.min_reviews is not None and self.max_reviews is not None and self.min_reviews > self.max_reviews:
            raise ValueError("Minimum reviews exceeds maximum reviews.")
        return self


class CreateCampaign(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    dataset_id: int = Field(ge=1)
    target_count: int = Field(default=500, ge=1, le=5000)
    max_api_budget: int = Field(default=0, ge=0, le=0)
    filters: BulkFilters = Field(default_factory=BulkFilters)
    approve_estimate: bool = False


def _filter_stmt(dataset_id: int, filters: BulkFilters):
    stmt = select(ImportedBusiness).where(ImportedBusiness.dataset_id == dataset_id)
    if filters.keyword.strip():
        needle = f"%{filters.keyword.strip()}%"
        stmt = stmt.where(or_(ImportedBusiness.name.ilike(needle), ImportedBusiness.category.ilike(needle)))
    if filters.categories:
        stmt = stmt.where(func.lower(ImportedBusiness.category).in_([value.strip().lower() for value in filters.categories]))
    for key in ("country", "state", "district"):
        value = getattr(filters, key).strip()
        if value:
            stmt = stmt.where(func.lower(getattr(ImportedBusiness, key)) == value.lower())
    if filters.cities:
        stmt = stmt.where(func.lower(ImportedBusiness.city).in_([value.strip().lower() for value in filters.cities]))
    if filters.excluded_cities:
        stmt = stmt.where(~func.lower(ImportedBusiness.city).in_([value.strip().lower() for value in filters.excluded_cities]))
    if filters.website_status != "all":
        stmt = stmt.where(ImportedBusiness.website_status == filters.website_status)
    if filters.business_status == "operational_only":
        stmt = stmt.where(ImportedBusiness.operating_status == "operational")
    elif filters.business_status == "include_temporary":
        stmt = stmt.where(ImportedBusiness.operating_status.in_(("operational", "temporarily_closed")))
    else:
        stmt = stmt.where(ImportedBusiness.operating_status != "permanently_closed")
    for attr, value, op in (("rating", filters.min_rating, "min"), ("rating", filters.max_rating, "max"),
                            ("reviews_count", filters.min_reviews, "min"), ("reviews_count", filters.max_reviews, "max")):
        if value is not None:
            column = getattr(ImportedBusiness, attr)
            stmt = stmt.where(column >= value if op == "min" else column <= value)
    return stmt


def _campaign_out(row: BulkCampaign):
    return {"id": row.id, "name": row.name, "dataset_id": row.dataset_id, "provider": row.provider,
            "provider_release": row.provider_release, "tile_cursor": row.tile_cursor, "max_tiles": row.max_tiles,
            "status": row.status,
            "target_count": row.target_count, "total_source": row.total_source, "examined": row.examined,
            "qualified": row.qualified, "duplicates": row.duplicates, "error": row.error,
            "filters": json.loads(row.filters_json), "created_at": row.created_at, "updated_at": row.updated_at,
            "api_requests": 0 if row.provider == "authorized_import" else None,
            "estimated_api_cost": 0 if row.provider == "authorized_import" else None}


@router.post("/campaigns/estimate")
def estimate(body: CreateCampaign, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    dataset = db.get(ImportDataset, body.dataset_id)
    if not dataset or not dataset.storage_permitted or not dataset.export_permitted:
        raise HTTPException(422, "Choose a dataset with storage and export permission.")
    matched = db.scalar(select(func.count()).select_from(_filter_stmt(body.dataset_id, body.filters).subquery())) or 0
    return {"dataset_records": dataset.records_count, "matching_records": matched,
            "target_count": body.target_count, "available_up_to_target": min(matched, body.target_count),
            "api_requests": 0, "estimated_api_cost": 0,
            "coverage": "Only records in this imported dataset; not a complete state/country business census.",
            "geography": "Exact country/state/district/city values in this dataset; no boundary geometry or external coverage."}


async def _enqueue(campaign_id: int):
    from vercel.queue import send
    await send("rds-bulk-discovery", {"campaign_id": campaign_id}, idempotency_key=f"bulk-{campaign_id}-{_now().timestamp()}")


@router.post("/campaigns", status_code=201)
async def create_campaign(body: CreateCampaign, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    if not body.approve_estimate:
        raise HTTPException(422, "Review and approve the estimate before starting.")
    summary = estimate(body, user, db)
    campaign = BulkCampaign(name=body.name.strip(), dataset_id=body.dataset_id, owner=user["username"],
                            filters_json=body.filters.model_dump_json(), status="queued", target_count=body.target_count,
                            total_source=summary["matching_records"], created_at=_now(), updated_at=_now())
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    try:
        await _enqueue(campaign.id)
    except Exception as exc:
        campaign.status = "failed"
        campaign.error = "Queue submission failed. Retry after checking Vercel Queues configuration."
        db.commit()
        raise HTTPException(503, campaign.error) from exc
    return _campaign_out(campaign)


@router.get("/campaigns")
def campaigns(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    stmt = select(BulkCampaign).order_by(BulkCampaign.id.desc()).limit(100)
    if user["role"] == "sales_executive":
        stmt = stmt.where(BulkCampaign.owner == user["username"])
    return [_campaign_out(row) for row in db.scalars(stmt)]


def _visible_campaign(db, campaign_id, user):
    row = db.get(BulkCampaign, campaign_id)
    if not row or (user["role"] == "sales_executive" and row.owner != user["username"]):
        raise HTTPException(404, "Campaign not found.")
    return row


@router.get("/campaigns/{campaign_id}")
def campaign(campaign_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return _campaign_out(_visible_campaign(db, campaign_id, user))


class CampaignAction(BaseModel):
    action: str = Field(pattern="^(pause|resume|cancel|retry)$")


@router.post("/campaigns/{campaign_id}/action")
async def campaign_action(campaign_id: int, body: CampaignAction, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = _visible_campaign(db, campaign_id, user)
    allowed = {"pause": {"queued", "running"}, "resume": {"paused"}, "cancel": {"queued", "running", "paused", "failed"},
               "retry": {"failed"}}
    if row.status not in allowed[body.action]:
        raise HTTPException(409, f"Cannot {body.action} a {row.status} campaign.")
    row.status = {"pause": "paused", "resume": "queued", "cancel": "cancelled", "retry": "queued"}[body.action]
    row.error = "" if body.action in {"resume", "retry"} else row.error
    row.updated_at = _now()
    db.commit()
    if body.action in {"resume", "retry"}:
        try:
            await _enqueue(row.id)
        except Exception as exc:
            row.status = "failed"
            row.error = "Queue submission failed."
            db.commit()
            raise HTTPException(503, row.error) from exc
    return _campaign_out(row)


def process_batch(campaign_id: int) -> bool:
    """Durable checkpoint: one bounded, idempotent transaction per queue delivery."""
    with SessionLocal() as db:
        row = db.scalar(select(BulkCampaign).where(BulkCampaign.id == campaign_id).with_for_update())
        if not row or row.provider != "authorized_import" or row.status not in {"queued", "running"}:
            return False
        dataset = db.get(ImportDataset, row.dataset_id)
        if not dataset or not dataset.storage_permitted or not dataset.export_permitted:
            row.status, row.error = "failed", "Dataset rights are unavailable."
            db.commit()
            return False
        row.status = "running"
        filters = BulkFilters.model_validate_json(row.filters_json)
        stmt = _filter_stmt(row.dataset_id, filters).where(ImportedBusiness.id > row.cursor_id).order_by(ImportedBusiness.id).limit(BATCH_SIZE)
        businesses = db.scalars(stmt).all()
        if not businesses:
            row.status = "completed"
            row.updated_at = _now()
            db.commit()
            return False
        seen_keys = set(db.scalars(select(ImportedBusiness.identity_key).join(
            BulkCandidate, BulkCandidate.business_id == ImportedBusiness.id).where(BulkCandidate.campaign_id == row.id)))
        for business in businesses:
            row.cursor_id = business.id
            row.examined += 1
            if business.identity_key in seen_keys:
                row.duplicates += 1
                continue
            db.add(BulkCandidate(campaign_id=row.id, business_id=business.id, created_at=_now()))
            seen_keys.add(business.identity_key)
            row.qualified += 1
            if row.qualified >= row.target_count:
                break
        more = row.qualified < row.target_count and len(businesses) == BATCH_SIZE
        if not more:
            row.status = "completed"
        row.updated_at = _now()
        db.commit()
        return more


def mark_failed(campaign_id: int) -> None:
    with SessionLocal() as db:
        row = db.get(BulkCampaign, campaign_id)
        if row and row.status in {"queued", "running"}:
            row.status = "failed"
            row.error = "Processing failed after five attempts. Review the source and retry this campaign."
            row.updated_at = _now()
            db.commit()


def _result_stmt(campaign_id: int, q: str = "", sort: str = "name", website_status: str = "all"):
    stmt = select(ImportedBusiness, ImportDataset).join(BulkCandidate, BulkCandidate.business_id == ImportedBusiness.id).join(
        ImportDataset, ImportDataset.id == ImportedBusiness.dataset_id).where(BulkCandidate.campaign_id == campaign_id)
    if q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(ImportedBusiness.name.ilike(needle), ImportedBusiness.city.ilike(needle),
                              ImportedBusiness.state.ilike(needle), ImportedBusiness.category.ilike(needle)))
    if website_status in {"listed", "not_listed", "unknown"}:
        stmt = stmt.where(ImportedBusiness.website_status == website_status)
    order = {"name": ImportedBusiness.name, "city": ImportedBusiness.city,
             "rating": ImportedBusiness.rating.desc(), "reviews": ImportedBusiness.reviews_count.desc()}.get(sort, ImportedBusiness.name)
    return stmt.order_by(order, ImportedBusiness.id)


def _business_out(row: ImportedBusiness, dataset: ImportDataset):
    return {"id": row.id, "dataset_id": row.dataset_id, "name": row.name, "phone": row.phone,
            "email": row.email, "whatsapp": row.whatsapp, "website": row.website,
            "website_status": row.website_status, "category": row.category, "city": row.city,
            "state": row.state, "country": row.country, "district": row.district,
            "address": row.address, "rating": float(row.rating) if row.rating is not None else None,
            "reviews_count": row.reviews_count, "operating_status": row.operating_status,
            "place_id": row.place_id, "company_id": row.company_id, "crm_status": "Saved" if row.company_id else "Not Saved",
            "source": dataset.source_label, "export_permitted": dataset.export_permitted}


@router.get("/campaigns/{campaign_id}/results")
def results(campaign_id: int, q: str = Query(default="", max_length=120), sort: str = "name",
            website_status: str = "all", limit: int = Query(default=25, ge=1, le=100),
            offset: int = Query(default=0, ge=0), user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    _visible_campaign(db, campaign_id, user)
    stmt = _result_stmt(campaign_id, q, sort, website_status)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.execute(stmt.offset(offset).limit(limit)).all()
    items = [_business_out(business, dataset) for business, dataset in rows]
    if user["role"] == "sales_executive":
        company_ids = {item["company_id"] for item in items if item["company_id"]}
        owned = set(db.scalars(select(Company.id).where(Company.id.in_(company_ids), Company.assigned_to == user["username"]))) if company_ids else set()
        for item in items:
            if item["company_id"] and item["company_id"] not in owned:
                item["company_id"], item["crm_status"] = None, "Not Saved"
    return {"items": items, "total": total,
            "limit": limit, "offset": offset}


class SaveBusinesses(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)


@router.post("/campaigns/{campaign_id}/save")
def save_businesses(campaign_id: int, body: SaveBusinesses, user: dict = Depends(actor), db: Session = Depends(get_db)):
    return _save_businesses(campaign_id, body, user, db)


def _save_businesses(campaign_id: int, body: SaveBusinesses, user: dict, db: Session, *, commit: bool = True):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    _visible_campaign(db, campaign_id, user)
    selected = set(body.ids)
    rows = db.execute(select(ImportedBusiness, ImportDataset).join(BulkCandidate, BulkCandidate.business_id == ImportedBusiness.id)
                      .join(ImportDataset, ImportDataset.id == ImportedBusiness.dataset_id)
                      .where(BulkCandidate.campaign_id == campaign_id, ImportedBusiness.id.in_(selected))).all()
    result = []
    for business, dataset in rows:
        if not dataset.storage_permitted or not dataset.export_permitted:
            result.append({"id": business.id, "status": "error", "detail": "Dataset rights are unavailable."})
            continue
        if business.company_id:
            company = db.get(Company, business.company_id)
            if user["role"] == "sales_executive" and company.assigned_to != user["username"]:
                result.append({"id": business.id, "status": "error", "detail": "This business is assigned to another team member."})
                continue
            result.append({"id": business.id, "status": "existing", "company_id": business.company_id})
            continue
        company = db.scalar(select(Company).where(Company.place_id == business.place_id)) if business.place_id else None
        if company and company.crm_saved:
            if user["role"] == "sales_executive" and company.assigned_to != user["username"]:
                result.append({"id": business.id, "status": "error", "detail": "This business is assigned to another team member."})
                continue
            business.company_id = company.id
            result.append({"id": business.id, "status": "existing", "company_id": company.id})
            continue
        if not company and business.address:
            company = db.scalar(select(Company).where(func.lower(Company.name) == business.name.lower(),
                                                      func.lower(Company.address) == business.address.lower(),
                                                      func.lower(Company.city) == business.city.lower(),
                                                      func.lower(Company.country) == business.country.lower(),
                                                      Company.crm_saved.is_(True)))
            if company:
                if user["role"] == "sales_executive" and company.assigned_to != user["username"]:
                    result.append({"id": business.id, "status": "error", "detail": "This business is assigned to another team member."})
                    continue
                business.company_id = company.id
                result.append({"id": business.id, "status": "existing", "company_id": company.id})
                continue
        if not company:
            company = Company(crm_saved=True, imported_dataset_id=dataset.id, place_id=business.place_id or None,
                              source=(dataset.source_label if dataset.provider == "overture" else f"Import: {dataset.source_label}")[:100],
                              assigned_to=user["username"])
            db.add(company)
        company.crm_saved = True
        company.imported_dataset_id = dataset.id
        if business.source_metadata and not company.source_metadata:
            company.source_metadata = business.source_metadata
        profile = {key: getattr(business, key) for key in ("name", "website", "category", "city", "state", "country", "address", "website_status")}
        contact = {key: getattr(business, key) for key in ("phone", "email")}
        metrics = {key: getattr(business, key) for key in ("rating", "reviews_count", "operating_status")}
        apply_authorized_enrichment(company, EnrichmentResult(profile_source=dataset.source_label,
                                    profile=profile, contact_source=dataset.source_label, contact=contact,
                                    metrics_source=dataset.source_label, metrics=metrics, storage_permitted=True))
        db.flush()
        if (business.phone or business.email or business.whatsapp) and not db.scalar(select(Contact.id).where(
                Contact.company_id == company.id, Contact.contact_type == "business")):
            db.add(Contact(company_id=company.id, contact_type="business", first_name="", email=business.email,
                           phone=business.phone, whatsapp=business.whatsapp, data_source=dataset.source_label,
                           assigned_to=user["username"], consent=False, whatsapp_consent=False))
        business.company_id = company.id
        result.append({"id": business.id, "status": "created", "company_id": company.id})
    for missing in selected - {business.id for business, _ in rows}:
        result.append({"id": missing, "status": "error", "detail": "Not found in this campaign."})
    if commit:
        db.commit()
    else:
        db.flush()
    return {"items": result, "created": sum(item["status"] == "created" for item in result),
            "existing": sum(item["status"] == "existing" for item in result),
            "errors": sum(item["status"] == "error" for item in result)}
