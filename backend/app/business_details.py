"""Resolve live listing details and independently held CRM details separately."""
import re
from dataclasses import dataclass, field
from typing import Mapping, Protocol

from .models import Company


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


def resolve_business_details(company: Company, live: dict | None) -> dict:
    """A field-shaped view model: CRM wins; Google values are explicitly read-only."""
    live = live or {}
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
        crm_value = getattr(company, key, None)
        has_crm = crm_value is not None and crm_value != ""
        if key in CONTACT_FIELDS:
            crm_source = company.contact_data_source
        elif key in METRIC_FIELDS:
            crm_source = company.metrics_data_source
        else:
            crm_source = company.profile_data_source or (company.source if not company.place_id else "")
        source = (f"CRM · {crm_source}" if crm_source else "CRM · source unverified") if has_crm else "Google Maps live" if live_value is not None and live_value != "" else "Unavailable"
        result[key] = {"value": crm_value if has_crm else live_value, "crm_value": crm_value,
                       "live_value": live_value, "source": source, "read_only": not has_crm,
                       "exportable": bool(has_crm and (independent_source(crm_source) if key in CONTACT_FIELDS + METRIC_FIELDS else profile_is_exportable(company)))}
    return result
