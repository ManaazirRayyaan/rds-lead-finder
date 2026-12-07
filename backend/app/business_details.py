"""Resolve live listing details and independently held CRM details separately."""
import re
from dataclasses import dataclass, field
from typing import Mapping, Protocol

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .models import Company, ImportDataset, ImportedBusiness, Lead


def independent_source(source: str) -> bool:
    return bool(source and source.strip() and not re.search(r"\b(?:google|maps|places api)\b", source, re.IGNORECASE))


def profile_is_exportable(company: Company) -> bool:
    if independent_source(company.profile_data_source):
        return True
    if company.place_id:
        return False
    return independent_source(company.source)


def authorized_company_name(company: Company | None) -> str:
    return company.name.strip() if company and profile_is_exportable(company) else ""


@dataclass(frozen=True)
class EnrichmentResult:
    """Only independently licensed data with a retention/outreach basis belongs here."""
    profile_source: str = ""
    profile: Mapping[str, str] = field(default_factory=dict)
    contact_source: str = ""
    contact: Mapping[str, str] = field(default_factory=dict)
    metrics_source: str = ""
    metrics: Mapping[str, float | int | str] = field(default_factory=dict)
    storage_permitted: bool = False


class BusinessEnrichmentProvider(Protocol):
    def lookup(self, company: Company) -> EnrichmentResult | None: ...


PROFILE_FIELDS = ("name", "website", "industry", "category", "address", "city", "state", "country", "website_status")
CONTACT_FIELDS = ("phone", "email")
METRIC_FIELDS = ("rating", "reviews_count", "operating_status")


def authorized_import_matches(
    db: Session, company_ids: set[int], place_ids: set[str],
) -> tuple[dict[int, tuple[ImportedBusiness, ImportDataset]],
           dict[str, tuple[ImportedBusiness, ImportDataset]]]:
    """Match retained independent records by explicit company FK or exact Place ID.

    Names, phone numbers and nearby addresses are never used as join keys.
    """
    conditions = []
    if company_ids:
        conditions.append(ImportedBusiness.company_id.in_(company_ids))
    if place_ids:
        conditions.append(ImportedBusiness.place_id.in_(place_ids))
    if not conditions:
        return {}, {}
    stmt = select(ImportedBusiness, ImportDataset).join(
        ImportDataset, ImportedBusiness.dataset_id == ImportDataset.id).where(
        or_(*conditions), ImportDataset.storage_permitted.is_(True),
        ImportDataset.export_permitted.is_(True)).order_by(ImportedBusiness.id.desc())
    by_company, by_place = {}, {}
    for imported, dataset in db.execute(stmt):
        if imported.company_id in company_ids:
            by_company.setdefault(imported.company_id, (imported, dataset))
        if imported.place_id in place_ids and imported.place_id:
            by_place.setdefault(imported.place_id, (imported, dataset))
    return by_company, by_place


def authorized_import_filter(*predicates):
    """Correlated exact-identity match for server-side CRM filtering."""
    return select(ImportedBusiness.id).join(
        ImportDataset, ImportedBusiness.dataset_id == ImportDataset.id).where(
        or_(ImportedBusiness.company_id == Company.id,
            and_(Company.place_id.is_not(None), ImportedBusiness.place_id != "",
                 ImportedBusiness.place_id == Company.place_id)),
        ImportDataset.storage_permitted.is_(True), ImportDataset.export_permitted.is_(True),
        or_(*predicates),
    ).correlate(Company).exists()


def authorized_saved_import_filter(*predicates):
    """Search only export-authorized records linked to a saved lead by an exact ID."""
    return select(ImportedBusiness.id).join(
        ImportDataset, ImportedBusiness.dataset_id == ImportDataset.id).where(
        or_(and_(Lead.company_id.is_not(None), ImportedBusiness.company_id == Lead.company_id),
            and_(ImportedBusiness.place_id != "", ImportedBusiness.place_id == Lead.place_id)),
        ImportDataset.storage_permitted.is_(True), ImportDataset.export_permitted.is_(True),
        or_(*predicates),
    ).correlate(Lead).exists()


def apply_authorized_enrichment(company: Company, result: EnrichmentResult) -> set[str]:
    """Fill gaps only; never overwrite an existing CRM value or ingest Maps content."""
    if not result.storage_permitted:
        raise ValueError("Enrichment requires storage permission.")
    changed = set()
    for fields, values, source_key, source in (
        (PROFILE_FIELDS, result.profile, "profile_data_source", result.profile_source),
        (CONTACT_FIELDS, result.contact, "contact_data_source", result.contact_source),
        (METRIC_FIELDS, result.metrics, "metrics_data_source", result.metrics_source),
    ):
        if values and not independent_source(source):
            raise ValueError(f"Enrichment requires an independent {source_key}.")
        for key in fields:
            value = values.get(key)
            if value is not None and value != "" and getattr(company, key) in (None, ""):
                setattr(company, key, value)
                changed.add(key)
        if changed.intersection(fields) and not getattr(company, source_key):
            setattr(company, source_key, source)
    return changed


def exportable_business_details(
    company: Company | None, imported: ImportedBusiness | None = None,
    dataset: ImportDataset | None = None,
) -> dict:
    """Resolve independently held fields by exact CRM/import linkage only.

    Every field carries its own origin; an imported dataset must explicitly grant
    both retention and export rights. No Google response is accepted here.
    """
    eligible_import = bool(imported and dataset and dataset.storage_permitted and dataset.export_permitted)
    fields = PROFILE_FIELDS + CONTACT_FIELDS + METRIC_FIELDS
    result = {}
    for key in fields:
        group = "contact" if key in CONTACT_FIELDS else "metrics" if key in METRIC_FIELDS else "profile"
        source = ""
        value = None
        verified_at = None
        source_record_id = None
        if company:
            allowed = (independent_source(company.contact_data_source) if group == "contact" else
                       independent_source(company.metrics_data_source) if group == "metrics" else
                       profile_is_exportable(company))
            candidate = getattr(company, key, None)
            if allowed and candidate is not None and candidate != "":
                value = candidate
                source = (company.contact_data_source if group == "contact" else
                          company.metrics_data_source if group == "metrics" else
                          company.profile_data_source or company.source)
                source_record_id = f"crm_company:{company.id}"
                verified_at = company.updated_at
        if (value is None or value == "") and eligible_import:
            candidate = getattr(imported, key, None)
            if candidate is not None and candidate != "":
                value = candidate
                source = dataset.source_label
                source_record_id = f"{dataset.provider}:{imported.id}"
                verified_at = imported.created_at
        result[key] = {"value": value, "source": source, "source_record_id": source_record_id,
                       "verified_at": verified_at, "storage_permitted": bool(source),
                       "exportable": bool(source),
                       "attribution": dataset.source_label if eligible_import and source_record_id == f"{dataset.provider}:{imported.id}" else ""}
    return result


def resolve_business_details(
    company: Company, live: dict | None,
    imported: ImportedBusiness | None = None, dataset: ImportDataset | None = None,
) -> dict:
    """A field-shaped view model: authorized CRM/import wins; Google is read-only."""
    live = live or {}
    exportable = exportable_business_details(company, imported, dataset)
    live_fields = {
        "name": live.get("name"), "phone": live.get("phone"), "website": live.get("website"),
        "industry": None, "category": live.get("category"), "email": None,
        "address": live.get("address"), "city": live.get("city"), "state": live.get("state"),
        "country": live.get("country"), "website_status": live.get("website_availability"),
        "rating": live.get("rating"), "reviews_count": live.get("review_count"),
        "operating_status": live.get("business_status"),
    }
    result = {}
    for key, live_value in live_fields.items():
        held = exportable[key]
        held_value = held["value"]
        has_held = held_value is not None and held_value != ""
        source = held["source"] if has_held else "Google Maps live" if live_value is not None and live_value != "" else "Unavailable"
        result[key] = {"value": held_value if has_held else live_value, "crm_value": getattr(company, key, None),
                       "live_value": live_value, "source": source, "read_only": not has_held,
                       "exportable": has_held, "source_record_id": held["source_record_id"],
                       "verified_at": held["verified_at"]}
    return result
