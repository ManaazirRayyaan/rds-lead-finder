"""Source-aware CRM exports. Google Places is never queried or copied here."""
import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import TypeAlias
from urllib.parse import urlsplit

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .business_details import authorized_import_filter, authorized_import_matches, authorized_saved_import_filter, exportable_business_details
from .models import BulkCandidate, BulkCampaign, CRMTask, Company, Contact, EmailMessage, ImportDataset, ImportedBusiness, Lead, WhatsAppMessage
from .places import maps_link

ExportValue: TypeAlias = str | int | float | Decimal | None
ExportRow: TypeAlias = dict[str, ExportValue]

LEGACY_COLUMNS = [
    "Record Type", "Lead ID", "Company ID", "Contact ID", "Business Name",
    "Business Category", "Industry", "Business Description", "Website URL",
    "Website Status", "Business Email", "Business Phone Number",
    "WhatsApp Number", "Street Address", "City", "State / Region", "Country",
    "Postal Code", "Contact First Name", "Contact Last Name", "Contact Full Name",
    "Job Title", "Contact Email", "Contact Phone", "Associated Business",
    "Google Place ID", "Google Maps URL", "Lead Source", "Lead Status",
    "Lead Priority", "Assigned Team Member", "Tags", "Notes", "Lead Notes", "Company Notes",
    "Contact Notes", "Date Added", "Last Updated", "Last Contacted", "Next Follow-up Date",
    "Rating (independent source)", "Reviews Count (independent source)", "Business Operating Status",
    "CRM Status", "Data Source", "Social Media Links", "Business Profile Data Source",
    "Business Contact Data Source", "Business Metrics Data Source", "Contact Data Source",
    "Business Field Sources",
]
PRIMARY_COLUMNS = [
    "Business Name", "Contact Number", "Email", "WhatsApp Number", "Website URL",
    "Website Status", "Business Category", "City", "State / Region", "Country",
    "Full Address", "Rating", "Reviews Count", "Business Status", "Lead Source",
    "CRM Status", "CRM Company ID", "Google Place ID", "Google Maps URL",
]
COLUMNS = PRIMARY_COLUMNS + [column for column in LEGACY_COLUMNS if column not in PRIMARY_COLUMNS]
MAX_EXPORT_ROWS = 10_000
TEXT_IDENTIFIERS = {"Contact Number", "Business Phone Number", "WhatsApp Number", "Contact Phone", "Postal Code"}


def preview(data: list[dict]) -> dict:
    missing = sum(not row.get("Business Name") or not row.get("Contact Number") or not row.get("Full Address") for row in data)
    return {
        "total": len(data),
        "with_business_name": sum(bool(row.get("Business Name")) for row in data),
        "with_phone": sum(bool(row.get("Contact Number")) for row in data),
        "with_address": sum(bool(row.get("Full Address")) for row in data),
        "with_exportable_contact": sum(bool(row.get("Contact Number") or row.get("Email")) for row in data),
        "with_website": sum(bool(row.get("Website URL")) for row in data),
        "with_exportable_rating": sum(row.get("Rating") not in (None, "") for row in data),
        "with_missing_core_fields": missing,
        "identifier_only": sum(not row.get("Business Name") and bool(row.get("Google Place ID")) for row in data),
        "excluded_due_to_source_rights": sum(not row.get("Business Name") and bool(row.get("Google Place ID")) for row in data),
        "note": "Google Places live listing details are not copied into files. Discover from Overture or import an independently export-authorized dataset to populate business fields.",
    }
NUMERIC_COLUMNS = {"Rating (independent source)", "Reviews Count (independent source)", "Rating", "Reviews Count"}


def _google_source(source: str) -> bool:
    return bool(re.search(r"\b(?:google|maps|places api)\b", source or "", flags=re.IGNORECASE))


def _date(value: datetime | None) -> str:
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_cell(value: object, column: str = "") -> str:
    """Prevent formula injection and keep text identifiers text-like in Excel CSV."""
    text = "" if value is None else str(value)
    if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    if column in TEXT_IDENTIFIERS and text.startswith("0") and text.isdigit():
        return "'" + text
    return text


def _visible_companies(db: Session, ids: set[int], user: dict) -> dict[int, Company]:
    if not ids:
        return {}
    stmt = select(Company).outerjoin(ImportDataset, Company.imported_dataset_id == ImportDataset.id).where(
        Company.id.in_(ids), Company.crm_saved.is_(True),
        or_(Company.imported_dataset_id.is_(None), ImportDataset.export_permitted.is_(True)))
    if user["role"] == "sales_executive":
        stmt = stmt.where(Company.assigned_to == user["username"])
    return {company.id: company for company in db.scalars(stmt)}


def _activity_dates(db: Session, company_ids: set[int], contact_ids: set[int]):
    last = {}
    if contact_ids:
        for cid, when in db.execute(select(EmailMessage.contact_id, func.max(EmailMessage.sent_at))
                                    .where(EmailMessage.contact_id.in_(contact_ids), EmailMessage.status == "sent")
                                    .group_by(EmailMessage.contact_id)):
            last[cid] = when
        for cid, when in db.execute(select(WhatsAppMessage.contact_id, func.max(WhatsAppMessage.created_at))
                                    .where(WhatsAppMessage.contact_id.in_(contact_ids),
                                           WhatsAppMessage.direction == "outbound",
                                           WhatsAppMessage.status.in_(("sent", "delivered", "read")))
                                    .group_by(WhatsAppMessage.contact_id)):
            if when and (cid not in last or when > last[cid]):
                last[cid] = when
    due = defaultdict(list)
    conditions = []
    if company_ids:
        conditions.append(CRMTask.company_id.in_(company_ids))
    if contact_ids:
        conditions.append(CRMTask.contact_id.in_(contact_ids))
    if conditions:
        for task in db.scalars(select(CRMTask).where(CRMTask.completed.is_(False), CRMTask.due_at.is_not(None),
                                                     or_(*conditions))):
            due[(task.company_id, task.contact_id)].append(task.due_at)
    return last, due


def _row(lead=None, company=None, contact=None, *, place_id="", last=None, due=None):
    pid = place_id or (lead.place_id if lead else company.place_id if company else "") or ""
    cid = contact.id if contact else None
    coid = company.id if company else None
    business_contact = bool(contact and contact.contact_type == "business")
    details = exportable_business_details(company)
    def held(key):
        value = details[key]["value"]
        return "" if value is None else value
    sourced = bool(details["phone"]["source"] or details["email"]["source"])
    contact_allowed = bool(contact and not _google_source(contact.data_source))
    contact_sourced = bool(contact and contact.data_source.strip() and contact_allowed)
    followups = (due.get((coid, cid), []) + (due.get((coid, None), []) if cid else [])) if due else []
    name = " ".join(filter(None, [contact.first_name, contact.last_name])) if contact_allowed and not business_contact else ""
    row = {
        "Record Type": "Saved lead" if lead else "CRM company/contact" if company and contact else "CRM contact" if contact else "CRM company" if company else "Search result (Place ID only)",
        "Lead ID": str(lead.id) if lead else "", "Company ID": str(coid) if coid else "",
        "Contact ID": str(cid) if cid else "", "Business Name": held("name"),
        "Business Category": held("category"), "Industry": held("industry"), "Business Description": "",
        "Website URL": held("website"),
        "Website Status": "Website Listed" if held("website") else "No Website Listed" if held("website_status") == "not_listed" else "Unknown",
        "Business Email": held("email"), "Business Phone Number": held("phone"),
        "WhatsApp Number": contact.whatsapp if contact_allowed and (not business_contact or sourced or contact_sourced) else "",
        "Street Address": held("address"), "City": held("city"),
        "State / Region": held("state"), "Country": held("country"),
        "Postal Code": "", "Contact First Name": contact.first_name if contact_allowed and not business_contact else "",
        "Contact Last Name": contact.last_name if contact_allowed and not business_contact else "",
        "Contact Full Name": name, "Job Title": contact.job_title if contact_allowed and not business_contact else "",
        "Contact Email": contact.email if contact_allowed and (not business_contact or sourced or contact_sourced) else "",
        "Contact Phone": contact.phone if contact_allowed and (not business_contact or sourced or contact_sourced) else "",
        "Associated Business": held("name"), "Google Place ID": pid,
        "Google Maps URL": maps_link(pid) if pid else "", "Lead Source": company.source if company else "",
        "Lead Status": company.stage if company else "", "Lead Priority": "",
        "Assigned Team Member": contact.assigned_to if contact and contact.assigned_to else company.assigned_to if company else "",
        "Tags": company.tags if company else "",
        "Notes": lead.notes if lead else contact.notes if contact else company.notes if company else "",
        "Lead Notes": lead.notes if lead else "",
        "Company Notes": company.notes if company else "", "Contact Notes": contact.notes if contact else "",
        "Date Added": _date(lead.created_at if lead else contact.created_at if contact else company.created_at if company else None),
        "Last Updated": _date(lead.updated_at if lead else contact.updated_at if contact else company.updated_at if company else None),
        "Last Contacted": _date(last.get(cid) if last and cid else None),
        "Next Follow-up Date": _date(min(followups) if followups else None),
        "Rating (independent source)": held("rating"),
        "Reviews Count (independent source)": held("reviews_count"),
        "Business Operating Status": held("operating_status"),
        "CRM Status": "Saved" if company else "Not saved",
        "Data Source": company.profile_data_source or company.source if company else "Google Places Place ID",
        "Social Media Links": "", "Business Profile Data Source": company.profile_data_source if company else "",
        "Business Contact Data Source": company.contact_data_source if company else "",
        "Business Metrics Data Source": company.metrics_data_source if company else "",
        "Contact Data Source": contact.data_source if contact else "",
        "Business Field Sources": _field_sources(details),
    }
    return _aliases(row)


def _aliases(row: ExportRow) -> ExportRow:
    row["Contact Number"] = row.get("Business Phone Number", "") or row.get("Contact Phone", "")
    row["Email"] = row.get("Business Email", "") or row.get("Contact Email", "")
    row["Full Address"] = row.get("Street Address", "")
    row["Rating"] = row.get("Rating (independent source)", "")
    row["Reviews Count"] = row.get("Reviews Count (independent source)", "")
    row["Business Status"] = row.get("Business Operating Status", "")
    row["CRM Company ID"] = row.get("Company ID", "")
    return row


def _field_sources(details: dict) -> str:
    return json.dumps({key: {"provider": item["source"], "record_id": item["source_record_id"],
                             "verified_at": _date(item["verified_at"])}
                       for key, item in details.items() if item["value"] is not None and item["value"] != ""},
                      ensure_ascii=False, separators=(",", ":"))


def _imported_row(business: ImportedBusiness, dataset: ImportDataset, *, lead=None,
                  company=None, contact=None, last=None, due=None) -> ExportRow:
    """Merge an export-authorized source with a CRM row, never with live Maps data."""
    row = _row(lead, company, contact, place_id=business.place_id, last=last, due=due)
    details = exportable_business_details(company, business, dataset)
    def held(key):
        value = details[key]["value"]
        return "" if value is None else value
    values = {
        "Business Name": held("name"), "Business Category": held("category"),
        "Website URL": held("website"),
        "Website Status": "Website Listed" if held("website") else "No Website Listed" if held("website_status") == "not_listed" else "Unknown",
        "Business Email": held("email"), "Business Phone Number": held("phone"),
        "WhatsApp Number": business.whatsapp,
        "Street Address": held("address"), "City": held("city"), "State / Region": held("state"),
        "Country": held("country"), "Rating (independent source)": held("rating"),
        "Reviews Count (independent source)": held("reviews_count"),
        "Business Operating Status": held("operating_status"),
        "Business Profile Data Source": details["name"]["source"] or details["website"]["source"] or dataset.source_label,
        "Business Contact Data Source": details["phone"]["source"] or details["email"]["source"],
        "Business Metrics Data Source": details["rating"]["source"] or details["reviews_count"]["source"],
        "Business Field Sources": _field_sources(details),
    }
    for key, value in values.items():
        if row.get(key) in (None, "", "Unknown") and value not in (None, ""):
            row[key] = value
    row["Website Status"] = values["Website Status"]
    row["Business Field Sources"] = _field_sources(details)
    row["Record Type"] = row["Record Type"] if lead or company else "Discovered business" if dataset.provider == "overture" else "Imported business"
    row["Lead Source"] = row["Lead Source"] or dataset.source_label
    row["Data Source"] = dataset.source_label
    row["Associated Business"] = row["Associated Business"] or business.name
    row["Google Place ID"] = row["Google Place ID"] or business.place_id
    row["Google Maps URL"] = row["Google Maps URL"] or (maps_link(business.place_id) if business.place_id else "")
    return _aliases(row)


def _preferred_contact(contacts: list[Contact], preferred_id: int | None = None) -> Contact | None:
    if preferred_id is not None:
        match = next((contact for contact in contacts if contact.id == preferred_id and contact.contact_type != "business"), None)
        if match:
            return match
    return next((contact for contact in contacts if contact.contact_type != "business" and contact.email), None) \
        or next((contact for contact in contacts if contact.contact_type != "business"), None) \
        or next(iter(contacts), None)


def collect_rows(db: Session, *, scope: str, user: dict, place_ids: list[str],
                 lead_ids: list[int], company_ids: list[int], contact_ids: list[int], q: str,
                 campaign_id: int = 0, business_ids: list[int] | None = None, website_status: str = "all",
                 category: str = "", city: str = "", sales_status: str = "") -> list[ExportRow]:
    """Fetch every matching CRM record without the UI's pagination limit."""
    q = q.strip()
    if scope in {"bulk_filtered", "bulk_selected"}:
        if not campaign_id:
            raise ValueError("Choose a bulk campaign.")
        campaign = db.get(BulkCampaign, campaign_id)
        if not campaign or (user["role"] == "sales_executive" and campaign.owner != user["username"]):
            raise ValueError("Bulk campaign not found.")
        stmt = select(ImportedBusiness, ImportDataset).join(BulkCandidate, BulkCandidate.business_id == ImportedBusiness.id).join(
            ImportDataset, ImportDataset.id == ImportedBusiness.dataset_id).where(
            BulkCandidate.campaign_id == campaign_id, ImportDataset.export_permitted.is_(True))
        if scope == "bulk_selected":
            stmt = stmt.where(ImportedBusiness.id.in_(business_ids or []))
        if q:
            needle = f"%{q}%"
            stmt = stmt.where(or_(ImportedBusiness.name.ilike(needle), ImportedBusiness.city.ilike(needle),
                                  ImportedBusiness.state.ilike(needle), ImportedBusiness.category.ilike(needle)))
        if website_status != "all":
            stmt = stmt.where(ImportedBusiness.website_status == website_status)
        pairs = db.execute(stmt.order_by(ImportedBusiness.id).limit(MAX_EXPORT_ROWS + 1)).all()
        if len(pairs) > MAX_EXPORT_ROWS:
            raise ValueError("Too many records for one export.")
        visible = _visible_companies(db, {business.company_id for business, _ in pairs if business.company_id}, user)
        return [_imported_row(business, dataset, company=visible.get(business.company_id))
                for business, dataset in pairs]
    leads, companies, contacts = [], [], []
    if scope in {"results", "selected", "saved", "saved_selected"}:
        stmt = select(Lead).outerjoin(Company, Lead.company_id == Company.id)
        if user["role"] == "sales_executive":
            stmt = stmt.where(Company.assigned_to == user["username"])
        if scope in {"results", "selected"}:
            stmt = stmt.where(Lead.place_id.in_(place_ids))
        elif scope == "saved_selected":
            stmt = stmt.where(Lead.id.in_(lead_ids))
        if q:
            needle = f"%{q}%"
            stmt = stmt.where(or_(Lead.notes.ilike(needle), Company.name.ilike(needle),
                                  Company.email.ilike(needle), Company.city.ilike(needle),
                                  Company.tags.ilike(needle), Lead.place_id.ilike(needle),
                                  authorized_saved_import_filter(ImportedBusiness.name.ilike(needle),
                                                                 ImportedBusiness.phone.ilike(needle),
                                                                 ImportedBusiness.city.ilike(needle))))
        leads = db.scalars(stmt.order_by(Lead.created_at.desc(), Lead.id.desc()).limit(MAX_EXPORT_ROWS + 1)).all()
    elif scope in {"companies", "companies_selected"}:
        stmt = select(Company).where(Company.crm_saved.is_(True))
        if user["role"] == "sales_executive":
            stmt = stmt.where(Company.assigned_to == user["username"])
        if scope == "companies_selected":
            stmt = stmt.where(Company.id.in_(company_ids))
        if q:
            needle = f"%{q}%"
            contact_match = select(Contact.id).where(Contact.company_id == Company.id,
                or_(Contact.first_name.ilike(needle), Contact.last_name.ilike(needle),
                    Contact.email.ilike(needle), Contact.phone.ilike(needle))).correlate(Company).exists()
            stmt = stmt.where(or_(Company.name.ilike(needle), Company.phone.ilike(needle),
                                  Company.email.ilike(needle), Company.place_id.ilike(needle), contact_match,
                                  authorized_import_filter(ImportedBusiness.name.ilike(needle),
                                                           ImportedBusiness.phone.ilike(needle),
                                                           ImportedBusiness.email.ilike(needle))))
        if scope == "companies":
            stmt = stmt.where(Company.archived.is_(False))
            if category:
                category_needle = f"%{category.strip()}%"
                stmt = stmt.where(or_(Company.category.ilike(category_needle), Company.industry.ilike(category_needle),
                                      authorized_import_filter(ImportedBusiness.category.ilike(category_needle))))
            if city:
                city_needle = f"%{city.strip()}%"
                stmt = stmt.where(or_(Company.city.ilike(city_needle),
                                      authorized_import_filter(ImportedBusiness.city.ilike(city_needle))))
            if sales_status:
                stmt = stmt.where(Company.sales_status == sales_status)
        companies = db.scalars(stmt.order_by(Company.updated_at.desc(), Company.id.desc()).limit(MAX_EXPORT_ROWS + 1)).all()
    else:
        stmt = select(Contact).outerjoin(Company, Contact.company_id == Company.id)
        if user["role"] == "sales_executive":
            stmt = stmt.where(Contact.assigned_to == user["username"])
        if scope == "contacts_selected":
            stmt = stmt.where(Contact.id.in_(contact_ids))
        if q:
            needle = f"%{q}%"
            stmt = stmt.where(or_(Contact.first_name.ilike(needle), Contact.last_name.ilike(needle),
                                  Contact.email.ilike(needle)))
        contacts = db.scalars(stmt.order_by(Contact.updated_at.desc(), Contact.id.desc()).limit(MAX_EXPORT_ROWS + 1)).all()
    if max(map(len, (leads, companies, contacts))) > MAX_EXPORT_ROWS:
        raise ValueError("Too many records for one export. Narrow the filter or select fewer records.")

    company_set = {lead.company_id for lead in leads if lead.company_id}
    company_set |= {company.id for company in companies}
    company_set |= {contact.company_id for contact in contacts if contact.company_id}
    company_map = _visible_companies(db, company_set, user)
    wanted_places = {company.place_id for company in company_map.values() if company.place_id}
    if scope in {"results", "selected", "saved", "saved_selected"}:
        wanted_places |= set(place_ids) if scope in {"results", "selected"} else {lead.place_id for lead in leads}
    imported_by_company, imported_by_place = authorized_import_matches(db, set(company_map), wanted_places)
    related = defaultdict(list)
    if scope != "contacts" and scope != "contacts_selected" and company_map:
        related_stmt = select(Contact).where(Contact.company_id.in_(company_map))
        if user["role"] == "sales_executive":
            related_stmt = related_stmt.where(Contact.assigned_to == user["username"])
        for contact in db.scalars(related_stmt.order_by(Contact.id)):
            related[contact.company_id].append(contact)
    contact_set = {contact.id for contact in contacts}
    contact_set |= {contact.id for group in related.values() for contact in group}
    last, due = _activity_dates(db, set(company_map), contact_set)

    output = []
    if scope in {"results", "selected", "saved", "saved_selected"}:
        by_place = {lead.place_id: lead for lead in leads}
        if scope in {"results", "selected"}:
            ordered = list(dict.fromkeys(place_ids))
        elif scope == "saved_selected":
            by_id = {lead.id: lead for lead in leads}
            ordered = [by_id[lead_id].place_id for lead_id in dict.fromkeys(lead_ids) if lead_id in by_id]
        else:
            ordered = [lead.place_id for lead in leads]
        for pid in ordered:
            lead = by_place.get(pid)
            if lead is None:
                imported = imported_by_place.get(pid)
                output.append(_imported_row(*imported) if imported else _row(place_id=pid))
                continue
            company = company_map.get(lead.company_id)
            linked = related.get(company.id, []) if company else []
            imported = (imported_by_company.get(company.id) if company else None) or imported_by_place.get(pid)
            contact = _preferred_contact(linked, lead.contact_id)
            output.append(_imported_row(*imported, lead=lead, company=company, contact=contact, last=last, due=due)
                          if imported else _row(lead, company, contact, last=last, due=due))
    elif scope in {"companies", "companies_selected"}:
        if scope == "companies_selected":
            by_id = {company.id: company for company in companies}
            companies = [by_id[cid] for cid in dict.fromkeys(company_ids) if cid in by_id]
        for company in companies:
            imported = imported_by_company.get(company.id) or imported_by_place.get(company.place_id)
            contact = _preferred_contact(related.get(company.id, []))
            output.append(_imported_row(*imported, company=company, contact=contact, last=last, due=due)
                          if imported else _row(company=company, contact=contact, last=last, due=due))
    else:
        if scope == "contacts_selected":
            by_id = {contact.id: contact for contact in contacts}
            contacts = [by_id[cid] for cid in dict.fromkeys(contact_ids) if cid in by_id]
        output = [(_imported_row(*(imported_by_company.get(contact.company_id) or imported_by_place.get(company_map[contact.company_id].place_id)),
                                 company=company_map.get(contact.company_id), contact=contact, last=last, due=due)
                   if contact.company_id in company_map and (contact.company_id in imported_by_company or company_map[contact.company_id].place_id in imported_by_place) else
                   _row(company=company_map.get(contact.company_id), contact=contact, last=last, due=due))
                  for contact in contacts]
    if len(output) > MAX_EXPORT_ROWS:
        raise ValueError("Too many rows for one export. Narrow the filter or select fewer records.")
    return output


def to_csv(data: list[ExportRow]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({column: _safe_cell(row.get(column), column) for column in COLUMNS} for row in data)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def to_xlsx(data: list[ExportRow]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "RDS CRM Export"
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="173B3E")
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 28
    maps_column = COLUMNS.index("Google Maps URL") + 1
    website_column = COLUMNS.index("Website URL") + 1
    for row_number, row in enumerate(data, start=2):
        # XLSX cells are stored as strings, so Excel preserves '+' and leading
        # zeroes without the CSV apostrophe prefix. Only '=' needs escaping.
        ws.append([
            float(row[column]) if column in {"Rating", "Rating (independent source)"} and row.get(column) not in (None, "") else
            int(row[column]) if column in {"Reviews Count", "Reviews Count (independent source)"} and row.get(column) not in (None, "") else
            "'" + str(row.get(column)) if str(row.get(column) or "").startswith("=") else str(row.get(column) or "")
            for column in COLUMNS
        ])
        if row.get("Google Maps URL"):
            ws.cell(row=row_number, column=maps_column).hyperlink = row["Google Maps URL"]
        website = row.get("Website URL")
        if isinstance(website, str):
            try:
                parsed = urlsplit(website)
                if parsed.scheme in {"https", "http"} and parsed.hostname:
                    ws.cell(row=row_number, column=website_column).hyperlink = website
            except ValueError:
                pass
        for column in TEXT_IDENTIFIERS:
            ws.cell(row=row_number, column=COLUMNS.index(column) + 1).number_format = "@"
    for idx, column in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = min(48, max(16, len(column) + 2))
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
