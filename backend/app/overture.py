"""On-demand Overture Places discovery, using STAC, GeoParquet and real boundaries.

No global dataset is downloaded. A queue delivery scans one bounded geographic
tile, then commits a database checkpoint before scheduling the next tile.
"""
import hashlib
import json
import math
import os
import re
from functools import lru_cache

import certifi
import httpx
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as fs
import pycountry
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from shapely import from_wkb, to_wkb
from shapely.geometry import Point, box, shape
from shapely.ops import unary_union
from sqlalchemy import select
from sqlalchemy.orm import Session

from .bulk import _campaign_out, _enqueue, _now, _operating_status
from .crm import _allow, actor
from .db import SessionLocal, get_db
from .models import BulkCampaign, BulkCandidate, ImportDataset, ImportedBusiness

router = APIRouter(prefix="/api/bulk/overture", tags=["bulk discovery"])
STAC = "https://stac.overturemaps.org"
BOUNDARIES = "https://www.geoboundaries.org/api/current/gbOpen"
SOURCE = "Overture Places"
MAX_REMOTE_BYTES = 25_000_000


class Search(BaseModel):
    name: str = Field(default="Overture business discovery", min_length=2, max_length=150)
    country: str = Field(min_length=2, max_length=100)
    state: str = Field(default="", max_length=100)
    district: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=100)
    scope: str = Field(default="state", pattern="^(country|state|district|city)$")
    category: str = Field(min_length=2, max_length=100)
    keyword: str = Field(default="", max_length=120)
    website_status: str = Field(default="all", pattern="^(all|listed|not_listed)$")
    business_status: str = Field(default="all", pattern="^(all|operational_only|include_temporary)$")
    has_phone: bool = False
    has_email: bool = False
    target_count: int = Field(default=1000, ge=1, le=5000)
    max_tiles: int = Field(default=20, ge=1, le=100)
    approve_estimate: bool = False

    @model_validator(mode="after")
    def location_valid(self):
        if self.scope in {"state", "district", "city"} and not self.state.strip():
            raise ValueError("Select a state or province for this scope.")
        if self.scope == "district" and not self.district.strip():
            raise ValueError("Select a district.")
        if self.scope == "city" and not self.city.strip():
            raise ValueError("Enter a city.")
        if self.scope == "country":
            self.state = self.district = self.city = ""
        elif self.scope == "state":
            self.district = self.city = ""
        elif self.scope == "district":
            self.city = ""
        return self


def _json(url: str, *, max_bytes: int = MAX_REMOTE_BYTES):
    if not url.startswith((STAC + "/", "https://www.geoboundaries.org/")):
        raise ValueError("Unexpected provider URL")
    with httpx.stream("GET", url, timeout=45, follow_redirects=False) as response:
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("Provider response exceeded the configured size limit")
            chunks.append(chunk)
    return json.loads(b"".join(chunks))


def _country(value: str):
    try:
        return pycountry.countries.lookup(value.strip())
    except LookupError as exc:
        raise HTTPException(422, "Choose a recognized country name or ISO code.") from exc


def _match(name: str, wanted: str) -> bool:
    return re.sub(r"[^a-z0-9]", "", name.casefold()) == re.sub(r"[^a-z0-9]", "", wanted.casefold())


def _boundary(iso3: str, level: str, name: str = "", within=None):
    meta = _json(f"{BOUNDARIES}/{iso3}/{level}/")
    if not isinstance(meta, dict) or not meta.get("simplifiedGeometryGeoJSON"):
        raise HTTPException(422, f"No {level} boundary available for this country.")
    content = _json(meta["simplifiedGeometryGeoJSON"])
    features = content.get("features", [])
    matches = []
    for feature in features:
        geom = shape(feature["geometry"])
        if name and not _match(str(feature.get("properties", {}).get("shapeName", "")), name):
            continue
        if within is not None and not geom.intersects(within):
            continue
        matches.append((geom, feature.get("properties", {})))
    if not matches:
        raise HTTPException(422, f"No matching {level} boundary found for {name or iso3}.")
    return unary_union([item[0] for item in matches]), matches[0][1], meta


def _geography(body: Search):
    country = _country(body.country)
    if body.scope == "country":
        geom, props, meta = _boundary(country.alpha_3, "ADM0")
        return geom, props, meta, country
    state, state_props, meta = _boundary(country.alpha_3, "ADM1", body.state)
    if body.scope == "district":
        geom, props, meta = _boundary(country.alpha_3, "ADM2", body.district, state)
        return geom, props, meta, country
    return state, state_props, meta, country


def _tiles(geom, scope: str):
    west, south, east, north = geom.bounds
    step = 5.0 if scope == "country" else 3.0
    out = []
    for x in range(math.ceil((east - west) / step)):
        for y in range(math.ceil((north - south) / step)):
            tile = (west + x * step, south + y * step, min(east, west + (x + 1) * step), min(north, south + (y + 1) * step))
            if geom.intersects(box(*tile)):
                out.append(tile)
    center = geom.centroid
    out.sort(key=lambda tile: box(*tile).centroid.distance(center))
    return out


def _release():
    release = str(_json(f"{STAC}/catalog.json", max_bytes=1_000_000).get("latest", ""))
    if not re.fullmatch(r"20\d\d-\d\d-\d\d\.\d+", release):
        raise HTTPException(503, "Overture's release catalog is unavailable.")
    return release


@router.post("/estimate")
def estimate(body: Search, user: dict = Depends(actor)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    geom, _, meta, country = _geography(body)
    tiles = _tiles(geom, body.scope)
    return {"provider": SOURCE, "release": _release(), "country_code": country.alpha_2,
            "boundary_source": meta.get("boundarySource", "geoBoundaries"),
            "boundary_license": meta.get("boundaryLicense", ""),
            "tiles_total": len(tiles), "tiles_budgeted": min(len(tiles), body.max_tiles),
            "target_count": body.target_count, "external_api_fee": 0,
            "note": "Overture downloads are free; Vercel functions, queues and transfer may be metered. "
                    "A tile is scanned once per queue delivery. Country searches may stop at the approved tile budget. "
                    "Ratings and review counts are unavailable from Overture."}


@router.post("/campaigns", status_code=201)
async def create_campaign(body: Search, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    if not body.approve_estimate:
        raise HTTPException(422, "Review and approve the provider and processing budget.")
    geom, _, meta, country = _geography(body)
    release = _release()
    tiles = _tiles(geom, body.scope)[:body.max_tiles]
    if not tiles:
        raise HTTPException(422, "No searchable geographic tiles found.")
    dataset = db.scalar(select(ImportDataset).where(ImportDataset.provider == "overture", ImportDataset.provider_release == release))
    if dataset is None:
        dataset = ImportDataset(provider="overture", provider_release=release, name=f"Overture Places {release}",
                                source_label=f"Overture Places {release}", imported_by="system",
                                rights_statement="Overture Places: CDLA Permissive 2.0, Apache 2.0, CC0; see overturemaps.org/attribution. "
                                                 f"Geographic boundary: {meta.get('boundarySource', 'geoBoundaries')} ({meta.get('boundaryLicense', '')}).",
                                storage_permitted=True, export_permitted=True, outreach_permitted=False,
                                records_count=0, created_at=_now())
        db.add(dataset)
        db.flush()
    filters = body.model_dump(exclude={"approve_estimate"})
    filters["country_code"] = country.alpha_2
    campaign = BulkCampaign(provider="overture", provider_release=release, name=body.name.strip(),
                            dataset_id=dataset.id, owner=user["username"], filters_json=json.dumps(filters),
                            boundary_wkb=to_wkb(geom), tile_grid_json=json.dumps(tiles), max_tiles=len(tiles),
                            tile_cursor=0, status="queued", target_count=body.target_count,
                            total_source=len(tiles), created_at=_now(), updated_at=_now())
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    try:
        await _enqueue(campaign.id)
    except Exception as exc:
        campaign.status, campaign.error = "failed", "Queue submission failed. Check Vercel Queues configuration."
        db.commit()
        raise HTTPException(503, campaign.error) from exc
    return _campaign_out(campaign)


@lru_cache(maxsize=3)
def _items(release: str):
    base = f"{STAC}/{release}/places/place/"
    collection = _json(base + "collection.json", max_bytes=2_000_000)
    result = []
    for link in collection.get("links", []):
        if link.get("rel") != "item" or not link.get("href", "").startswith(base):
            continue
        item = _json(link["href"], max_bytes=1_000_000)
        url = item.get("assets", {}).get("aws", {}).get("alternate", {}).get("s3", {}).get("href", "")
        if not url.startswith(f"s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/"):
            continue
        result.append((tuple(item["bbox"]), url[5:]))
    if not result:
        raise RuntimeError("Overture STAC has no place files for this release.")
    return tuple(result)


def _category_expression(category: str):
    pattern = _category_pattern(category)
    return pc.match_substring_regex(pc.field("taxonomy", "primary"), pattern, ignore_case=True) | \
        pc.match_substring_regex(pc.field("basic_category"), pattern, ignore_case=True)


def _category_pattern(category: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", category.casefold()).strip("_")
    if normalized in {"dental_clinics", "dental_clinic", "dentists", "dentist"}:
        return r"^(dental_clinic|dentist|general_dentistry|cosmetic_dentistry|pediatric_dentistry|orthodontist|orthodontics|endodontist|endodontics|periodontist|periodontics|prosthodontist|prosthodontics|denturist)$"
    singular = normalized[:-1] if normalized.endswith("s") else normalized
    if len(singular) < 3:
        raise ValueError("Category search must have at least three letters.")
    return rf"(^|_){re.escape(singular)}[a-z]*(_|$)"


def _region_name(region: str, country_code: str) -> str:
    value = region.strip()
    if not value:
        return ""
    code = value if value.upper().startswith(country_code.upper() + "-") else f"{country_code.upper()}-{value}"
    subdivision = pycountry.subdivisions.get(code=code.upper())
    return subdivision.name if subdivision else value


def _scan(release: str, tile, boundary, filters: dict, remaining: int):
    tile_geometry = box(*tile)
    files = [path for bounds, path in _items(release) if bounds[0] < tile[2] and bounds[2] > tile[0]
             and bounds[1] < tile[3] and bounds[3] > tile[1]]
    if not files:
        return [], 0
    # Use certifi rather than disabling certificate checks on local Python/Arrow.
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    source = ds.dataset(files, filesystem=fs.S3FileSystem(anonymous=True, region="us-west-2"))
    expr = ((pc.field("bbox", "xmin") < tile[2]) & (pc.field("bbox", "xmax") > tile[0]) &
            (pc.field("bbox", "ymin") < tile[3]) & (pc.field("bbox", "ymax") > tile[1]) &
            _category_expression(filters["category"]))
    scanner = source.scanner(columns=["id", "bbox", "names", "taxonomy", "basic_category", "addresses",
                                      "phones", "emails", "websites", "sources", "operating_status"],
                             filter=expr, batch_size=512, use_threads=True)
    found, examined, ids = [], 0, set()
    category_pattern = re.compile(_category_pattern(filters["category"]), re.IGNORECASE)
    for batch in scanner.to_batches():
        for row in batch.to_pylist():
            examined += 1
            external_id = str(row.get("id") or "")
            if not external_id or external_id in ids:
                continue
            bbox = row.get("bbox") or {}
            longitude = float(bbox.get("xmin") or 0)
            latitude = float(bbox.get("ymin") or 0)
            point = Point(longitude, latitude)
            if not tile_geometry.covers(point) or not boundary.covers(point):
                continue
            name = str((row.get("names") or {}).get("primary") or "").strip()
            if not name:
                continue
            address = (row.get("addresses") or [{}])[0] or {}
            city = str(address.get("locality") or "")
            category = str((row.get("taxonomy") or {}).get("primary") or row.get("basic_category") or "")
            if not category_pattern.search(category):
                continue
            if filters.get("keyword") and filters["keyword"].casefold() not in f"{name} {category}".casefold():
                continue
            if filters.get("scope") == "city" and not _match(city, filters.get("city", "")):
                continue
            website = str((row.get("websites") or [""])[0] or "")
            phone = str((row.get("phones") or [""])[0] or "")
            email = str((row.get("emails") or [""])[0] or "")
            website_status = "listed" if website else "not_listed"
            status = _operating_status({"operating_status": row.get("operating_status") or ""})
            if filters.get("website_status") not in {"all", website_status}:
                continue
            if (filters.get("has_phone") and not phone) or (filters.get("has_email") and not email):
                continue
            if status == "permanently_closed" or filters.get("business_status") == "operational_only" and status != "operational":
                continue
            if filters.get("business_status") == "include_temporary" and status not in {"operational", "temporarily_closed"}:
                continue
            ids.add(external_id)
            region = str(address.get("region") or "")
            if filters.get("scope") == "country":
                state = _region_name(region, filters["country_code"])[:100]
            else:
                state = filters.get("state", "")[:100]
            found.append({"external_id": external_id, "name": name[:255], "phone": phone[:100], "email": email[:255],
                          "website": website[:500], "website_status": website_status, "category": category[:150],
                          "city": city[:100], "state": state,
                          "country": filters["country"][:100], "district": filters.get("district", "")[:100],
                          "address": str(address.get("freeform") or "")[:4000], "operating_status": status,
                          "source_metadata": json.dumps({"release": release, "longitude": longitude,
                                                         "latitude": latitude, "sources": (row.get("sources") or [])[:10]},
                                                        default=str)})
            if len(found) >= remaining:
                return found, examined
    return found, examined


def process_batch(campaign_id: int) -> bool:
    """Idempotent, bounded one-tile delivery; pause/cancel survive worker restarts."""
    with SessionLocal() as db:
        campaign = db.get(BulkCampaign, campaign_id)
        if not campaign or campaign.provider != "overture" or campaign.status not in {"queued", "running"}:
            return False
        tiles = json.loads(campaign.tile_grid_json)
        if campaign.tile_cursor >= len(tiles) or campaign.qualified >= campaign.target_count:
            campaign.status = "completed"
            db.commit()
            return False
        tile_index, tile = campaign.tile_cursor, tiles[campaign.tile_cursor]
        release, boundary = campaign.provider_release, from_wkb(campaign.boundary_wkb)
        filters = json.loads(campaign.filters_json)
        remaining = campaign.target_count - campaign.qualified
        campaign.status, campaign.updated_at = "running", _now()
        db.commit()
    records, examined = _scan(release, tile, boundary, filters, remaining)
    with SessionLocal() as db:
        campaign = db.scalar(select(BulkCampaign).where(BulkCampaign.id == campaign_id).with_for_update())
        if not campaign or campaign.status not in {"queued", "running"} or campaign.tile_cursor != tile_index:
            return False
        dataset = db.scalar(select(ImportDataset).where(ImportDataset.id == campaign.dataset_id).with_for_update())
        if not dataset or dataset.provider != "overture" or not dataset.export_permitted:
            campaign.status, campaign.error = "failed", "Overture dataset permissions are unavailable."
            db.commit()
            return False
        ids = [record["external_id"] for record in records]
        existing = {row.external_id: row for row in db.scalars(select(ImportedBusiness).where(
            ImportedBusiness.dataset_id == dataset.id, ImportedBusiness.external_id.in_(ids)))} if ids else {}
        additions = []
        for record in records:
            if record["external_id"] in existing:
                campaign.duplicates += 1
                continue
            dataset.records_count += 1
            business = ImportedBusiness(dataset_id=dataset.id, source_row=dataset.records_count,
                                        identity_key=hashlib.sha256(f"overture:{record['external_id']}".encode()).hexdigest(),
                                        external_id=record["external_id"], created_at=_now(), **{key: value for key, value in record.items() if key != "external_id"})
            additions.append(business)
            existing[record["external_id"]] = business
        db.add_all(additions)
        db.flush()
        linked = set(db.scalars(select(BulkCandidate.business_id).where(BulkCandidate.campaign_id == campaign_id,
                                                                       BulkCandidate.business_id.in_([row.id for row in existing.values()]))))
        for record in records:
            business = existing[record["external_id"]]
            if business.id not in linked and campaign.qualified < campaign.target_count:
                db.add(BulkCandidate(campaign_id=campaign_id, business_id=business.id, created_at=_now()))
                linked.add(business.id)
                campaign.qualified += 1
        campaign.examined += examined
        campaign.tile_cursor += 1
        campaign.updated_at = _now()
        more = campaign.qualified < campaign.target_count and campaign.tile_cursor < len(tiles)
        if not more:
            campaign.status = "completed"
        db.commit()
        return more
