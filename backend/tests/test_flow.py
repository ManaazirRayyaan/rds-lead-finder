"""End-to-end check of search -> save -> list -> export against a fake Google transport.

The fake only exists here, to prove the request shape and parsing. The app itself
never uses mock data.
"""
import io
import csv
import json
import os
import tempfile
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from openpyxl import load_workbook
from pwdlib import PasswordHash
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

tmp = tempfile.mkdtemp()
TEST_PASSWORD = "Correct-Horse-Battery-Staple-42"
os.environ.update(
    DATABASE_URL=f"sqlite:///{tmp}/t.db",
    GOOGLE_MAPS_API_KEY="test-key",
    ADMIN_USERNAME="admin",
    ADMIN_PASSWORD_HASH=PasswordHash.recommended().hash(TEST_PASSWORD),
    SESSION_SECRET="test-session-secret-that-is-at-least-32-characters",
    AUTH_COOKIE_SECURE="false",
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.export import COLUMNS, to_csv, to_xlsx  # noqa: E402
from app.business_details import EnrichmentResult, apply_authorized_enrichment, resolve_business_details  # noqa: E402
from app.db import SessionLocal, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AccountProfile, Activity, AutoPilotCampaign, AutoPilotRun, AutoPilotSettings, AutomationSettings, BusinessSettings, BulkCampaign, BulkCandidate, Company, Contact, CRMImportJob, CRMTask, CRMUser, Deal, DiscoveredProspect, DiscoveryCampaign, DiscoveryRun, EmailMessage, Engagement, GmailConnection, ImportDataset, ImportedBusiness, Lead, QualifiedLead, WhatsAppIntegration, WhatsAppMessage, WhatsAppWebhookEvent  # noqa: E402
from app.places import CENTER_MASK, DETAILS_MASK, SEARCH_MASK, PlacesClient, maps_link, normalize  # noqa: E402
from app.config import get_settings  # noqa: E402
from app import communications  # noqa: E402
from app import whatsapp  # noqa: E402
from app import bulk  # noqa: E402
from app import overture  # noqa: E402
from app import autopilot  # noqa: E402
from app import crm_import  # noqa: E402
from cryptography.fernet import Fernet  # noqa: E402
import hashlib  # noqa: E402
import hmac  # noqa: E402

PLACES = {
    "A1": {"id": "A1", "displayName": {"text": "Smile Dental"}, "formattedAddress": "HSR Layout, Bengaluru",
           "primaryTypeDisplayName": {"text": "Dental clinic"}, "addressComponents": [{"longText": "Bengaluru", "types": ["locality"]}, {"longText": "India", "types": ["country"]}],
           "nationalPhoneNumber": "080 1234 5678", "internationalPhoneNumber": "+91 80 1234 5678",
           "websiteUri": "https://smile.example", "rating": 4.6, "userRatingCount": 1234,
           "businessStatus": "OPERATIONAL", "googleMapsUri": "https://maps.google.com/?cid=1"},
    "B2": {"id": "B2", "displayName": {"text": "Care Clinic"}, "formattedAddress": "Sector 2, Bengaluru", "businessStatus": "OPERATIONAL"},
    "C3": {"id": "C3", "displayName": {"text": "Bright Teeth"}, "formattedAddress": "Sector 7, Bengaluru",
           "nationalPhoneNumber": "099 000 1111", "businessStatus": "OPERATIONAL"},
    "SWAMI": {"id": "SWAMI", "displayName": {"text": "SWAMI DENTAL CLINIC"},
              "nationalPhoneNumber": "086682 28045", "rating": 4.9, "userRatingCount": 811,
              "businessStatus": "OPERATIONAL", "formattedAddress": "Wanjari Hospital Building, 181, Umred Rd, Nagpur, Maharashtra 440024, India",
              "addressComponents": [{"longText": "Nagpur", "types": ["locality"]}, {"longText": "Maharashtra", "types": ["administrative_area_level_1"]}, {"longText": "India", "types": ["country"]}]},
}
FILTER_PLACES = [
    {"id": "F1", "displayName": {"text": "No-site high reviews"}, "businessStatus": "OPERATIONAL", "rating": 4.5, "userRatingCount": 75},
    {"id": "F2", "displayName": {"text": "Site low reviews"}, "websiteUri": "https://site.example", "businessStatus": "OPERATIONAL", "rating": 3.5, "userRatingCount": 10},
    {"id": "F3", "displayName": {"text": "Temporary"}, "businessStatus": "CLOSED_TEMPORARILY", "rating": 4.0, "userRatingCount": 50},
    {"id": "F4", "displayName": {"text": "Permanent"}, "businessStatus": "CLOSED_PERMANENTLY", "rating": 5.0, "userRatingCount": 500},
    {"id": "F5", "displayName": {"text": "Unknown status"}, "rating": 4.8, "userRatingCount": 100},
    {"id": "F6", "displayName": {"text": "Invalid website field"}, "websiteUri": None, "businessStatus": "OPERATIONAL", "rating": 4.0, "userRatingCount": 100},
    {"id": "F7", "displayName": {"text": "Zero reviews"}, "businessStatus": "OPERATIONAL", "userRatingCount": 0},
    {"id": "F8", "displayName": {"text": "Future"}, "businessStatus": "FUTURE_OPENING", "rating": 4.2, "userRatingCount": 25},
]
calls = []
urls = []


def google(request: httpx.Request) -> httpx.Response:
    assert request.headers["X-Goog-Api-Key"] == "test-key"
    mask = request.headers["X-Goog-FieldMask"]
    if request.method == "POST":
        body = json.loads(request.content)
        calls.append(body)
        if mask == CENTER_MASK:
            return httpx.Response(200, json={"places": [{"location": {"latitude": 12.9, "longitude": 77.6}}]})
        assert mask == SEARCH_MASK
        assert "places.rating" in mask and "places.userRatingCount" in mask and "places.businessStatus" in mask
        if "Quota Fixture" in body["textQuery"]:
            return httpx.Response(429, json={"error": {"message": "quota limit"}})
        if "Filter Fixture" in body["textQuery"]:
            if body.get("pageToken") == "FILTER_PAGE_2":
                return httpx.Response(200, json={"places": [FILTER_PLACES[0], *FILTER_PLACES[4:]]})
            return httpx.Response(200, json={"places": FILTER_PLACES[:4], "nextPageToken": "FILTER_PAGE_2"})
        if body.get("pageToken") == "T2":
            return httpx.Response(200, json={"places": [PLACES["A1"], PLACES["C3"]]})
        return httpx.Response(200, json={"places": [PLACES["A1"], PLACES["B2"]], "nextPageToken": "T2"})
    pid = request.url.path.rsplit("/", 1)[-1]
    assert mask == DETAILS_MASK
    assert "rating" in mask and "userRatingCount" in mask and "businessStatus" in mask
    urls.append(str(request.url))
    if pid == "ERR":
        return httpx.Response(500, json={"error": {"message": "temporary failure"}})
    if pid == "MAL":
        return httpx.Response(200, text="not json")
    if pid.startswith("COMPANY25-"):
        number = int(pid.rsplit("-", 1)[-1])
        return httpx.Response(200, json={"id": pid, "displayName": {"text": f"Live Company {number:02d}"},
                                          "formattedAddress": f"{number} Test Street, Bengaluru",
                                          "businessStatus": "OPERATIONAL"})
    if pid in PLACES:
        return httpx.Response(200, json=PLACES[pid])
    return httpx.Response(404, json={"error": {"message": "gone"}})


@pytest.fixture(scope="module")
def client():
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    with TestClient(app) as c:
        app.state.places = PlacesClient("test-key", transport=httpx.MockTransport(google))
        yield c


@pytest.fixture(autouse=True)
def clean_state(client):
    calls.clear()
    urls.clear()
    client.cookies.clear()
    with SessionLocal() as db:
        for model in (WhatsAppWebhookEvent, WhatsAppMessage, CRMImportJob, QualifiedLead, AutoPilotRun, AutoPilotCampaign, AutoPilotSettings, BulkCandidate, BulkCampaign, ImportedBusiness, DiscoveredProspect, DiscoveryRun, DiscoveryCampaign, AutomationSettings, EmailMessage, GmailConnection, WhatsAppIntegration, Activity, Engagement, CRMTask, Deal, Contact, Company, ImportDataset, CRMUser, AccountProfile, BusinessSettings):
            db.execute(delete(model))
        db.execute(delete(Lead))
        db.commit()
    yield


@pytest.fixture
def logged_in(client):
    response = client.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    assert response.status_code == 200
    return client


def test_auth_required(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    login = client.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    assert login.status_code == 200
    assert "HttpOnly" in login.headers["set-cookie"] and "SameSite=lax" in login.headers["set-cookie"]
    assert client.get("/api/auth/me").json() == {"username": "admin"}
    response = client.get("/api/status")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert client.post("/api/auth/logout").json() == {"signed_out": True}
    assert client.get("/api/status").status_code == 401


def test_shared_crm_import_place_ids_and_saved_all_matching(logged_in):
    ids = [f"bulk-place-{index}" for index in range(100)]
    payload = {"source": "places", "place_ids": ids}
    preview = logged_in.post("/api/crm/leads/bulk-import/preview", json=payload)
    assert preview.status_code == 200 and preview.json()["new"] == 100
    result = logged_in.post("/api/crm/leads/bulk-import", json={**payload, "selection_digest": preview.json()["selection_digest"]})
    assert result.status_code == 200, result.text
    assert result.json()["created"] == 100 and result.json()["errors"] == 0
    assert logged_in.post("/api/crm/leads/bulk-import", json=payload).json()["existing"] == 100
    with SessionLocal() as db:
        companies = list(db.scalars(select(Company).where(Company.place_id.in_(ids))))
        assert len(companies) == 100 and all(not row.name and not row.phone for row in companies)
    more = [f"saved-place-{index}" for index in range(120)]
    assert logged_in.post("/api/leads", json={"place_ids": more}).status_code == 200
    saved = {"source": "saved", "all_matching": True, "q": "saved-place"}
    selected = logged_in.post("/api/crm/leads/bulk-import/preview", json=saved).json()
    assert selected["total"] == 120 and selected["new"] == 120
    assert logged_in.post("/api/leads", json={"place_ids": ["saved-place-new"]}).status_code == 200
    stale = logged_in.post("/api/crm/leads/bulk-import", json={**saved, "selection_digest": selected["selection_digest"]})
    assert stale.status_code == 409
    imported = logged_in.post("/api/crm/leads/bulk-import", json=saved)
    assert imported.status_code == 200 and imported.json()["created"] == 121
    first = logged_in.get("/api/leads?limit=100&offset=0&q=saved-place").json()
    second = logged_in.get("/api/leads?limit=100&offset=100&q=saved-place").json()
    assert all(row["company_id"] for row in first["items"] + second["items"])


def test_shared_crm_import_bulk_all_filtered_and_idempotent(logged_in):
    with SessionLocal() as db:
        dataset = ImportDataset(provider="authorized_import", name="Fixture", source_label="Independent fixture", imported_by="admin",
                                rights_statement="Owned independently for CRM testing", storage_permitted=True, export_permitted=True,
                                outreach_permitted=False, records_count=2)
        db.add(dataset); db.flush()
        campaign = BulkCampaign(provider="authorized_import", provider_release="", name="Fixture campaign", dataset_id=dataset.id,
                                owner="admin", filters_json="{}", status="completed", target_count=2)
        db.add(campaign); db.flush()
        for index, website in enumerate(("listed", "not_listed"), 1):
            business = ImportedBusiness(dataset_id=dataset.id, source_row=index, identity_key=f"fixture-{index}",
                                        name=f"Fixture Business {index}", phone=f"+91990000000{index}", category="Dental clinic",
                                        country="India", state="Maharashtra", city="Pune", address=f"Road {index}", website_status=website)
            db.add(business); db.flush()
            db.add(BulkCandidate(campaign_id=campaign.id, business_id=business.id))
        campaign_id = campaign.id
        db.commit()
    payload = {"source": "bulk", "campaign_id": campaign_id, "all_matching": True, "website_status": "listed"}
    preview = logged_in.post("/api/crm/leads/bulk-import/preview", json=payload)
    assert preview.status_code == 200 and preview.json()["total"] == 1
    saved = logged_in.post("/api/crm/leads/bulk-import", json={**payload, "selection_digest": preview.json()["selection_digest"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["created"] == 1
    assert logged_in.post("/api/crm/leads/bulk-import", json=payload).json()["existing"] == 1
    company = logged_in.get(f"/api/crm/companies/{saved.json()['items'][0]['company_id']}").json()
    assert company["name"] == "Fixture Business 1" and company["phone"] == "+919900000001"


def test_background_crm_import_250_checkpoint_and_retry_safe(logged_in, monkeypatch):
    queued = []

    async def enqueue(job_id, cursor):
        queued.append((job_id, cursor))

    monkeypatch.setattr(crm_import, "_enqueue_import", enqueue)
    ids = [f"queued-place-{index}" for index in range(250)]
    for start in (0, 200):
        assert logged_in.post("/api/leads", json={"place_ids": ids[start:start + 200]}).status_code == 200
    payload = {"source": "saved", "all_matching": True, "q": "queued-place", "idempotency_key": "import-250-once"}
    preview = logged_in.post("/api/crm/leads/bulk-import/preview", json=payload).json()
    assert preview["total"] == 250
    job = logged_in.post("/api/crm/leads/bulk-import/jobs", json={**payload, "selection_digest": preview["selection_digest"]})
    assert job.status_code == 201, job.text
    job_id = job.json()["id"]
    assert queued == [(job_id, 0)]
    assert logged_in.post("/api/crm/leads/bulk-import/jobs", json=payload).json()["id"] == job_id
    for index in range(10):
        assert crm_import.process_import_job(job_id) is (index < 9)
        assert logged_in.get(f"/api/crm/leads/bulk-import/jobs/{job_id}").json()["created"] == (index + 1) * 25
    assert crm_import.process_import_job(job_id) is False  # duplicate delivery
    finished = logged_in.get(f"/api/crm/leads/bulk-import/jobs/{job_id}/results").json()
    assert finished["status"] == "completed" and finished["pending"] == 0
    assert finished["created"] == 250 and len(finished["items"]) == 250
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Company.id))) == 250


def test_search_paginates_and_dedupes(logged_in):
    client = logged_in
    r = client.post("/api/search", json={"category": "Dental clinics", "location": "Bengaluru", "locality": "HSR Layout"})
    assert r.status_code == 200
    data = r.json()
    assert [p["place_id"] for p in data["results"]] == ["A1", "B2", "C3"]
    assert data["results"][0]["phone_tel"] == "+918012345678"
    assert data["results"][0]["rating"] == 4.6
    assert data["results"][0]["review_count"] == 1234
    assert data["results"][1]["rating"] is None
    assert data["results"][1]["review_count"] is None
    assert data["results"][1]["website"] == ""
    assert data["results"][1]["maps_url"].endswith("query_place_id=B2")
    assert calls[-2]["textQuery"] == "Dental clinics in HSR Layout, Bengaluru"


def test_radius_uses_rectangle(logged_in):
    client = logged_in
    client.post("/api/search", json={"category": "Gyms", "location": "Bengaluru", "radius_m": 2000, "max_pages": 1})
    assert "locationRestriction" in calls[-1] and calls[-1]["textQuery"] == "Gyms"


def test_radius_pagination_reuses_center_without_extra_lookup(logged_in):
    first = logged_in.post("/api/search", json={"category": "Gyms", "location": "Bengaluru", "radius_m": 2000, "max_pages": 1}).json()
    assert first["location_center"] == {"lat": 12.9, "lng": 77.6}
    before = len(calls)
    second = logged_in.post("/api/search", json={"category": "Gyms", "location": "Bengaluru", "radius_m": 2000, "max_pages": 1, "page_token": first["next_page_token"], "center_lat": first["location_center"]["lat"], "center_lng": first["location_center"]["lng"]})
    assert second.status_code == 200
    assert len(calls) == before + 1
    assert calls[-1]["locationRestriction"] == calls[-2]["locationRestriction"]


def test_request_validation(logged_in):
    client = logged_in
    assert client.post("/api/search", json={"category": "  ", "location": "Bengaluru"}).status_code == 422
    assert client.get("/api/leads?offset=-1").status_code == 422
    assert client.post("/api/leads", json={"place_ids": [" "]}).status_code == 422


def _filtered(client, **filters):
    response = client.post("/api/search", json={"category": "Filter Fixture", "location": "Bengaluru", **filters})
    assert response.status_code == 200, response.text
    return response.json()


def test_website_filter_uses_reported_field_and_excludes_unknown(logged_in):
    no_site = _filtered(logged_in, website_availability="no_website")
    assert [r["place_id"] for r in no_site["results"]] == ["F1", "F7"]
    assert all(r["website_availability"] == "no_website_reported" for r in no_site["results"])
    with_site = _filtered(logged_in, website_availability="has_website")
    assert [r["place_id"] for r in with_site["results"]] == ["F2"]
    assert no_site["candidates_examined"] == 8 and no_site["matched_count"] == 2
    assert len(no_site["candidate_place_ids"]) == 8 and no_site["pages_fetched"] == 2
    assert not urls  # Search uses fields already returned by Text Search, not Place Details.
    assert normalize({"id": "x"})["website_availability"] == "unknown"
    assert normalize({"id": "x"}, website_requested=True)["website_availability"] == "no_website_reported"
    assert normalize({"id": "x", "websiteUri": None}, website_requested=True)["website_availability"] == "unknown"


def test_review_and_rating_ranges_are_inclusive_and_missing_values_do_not_match(logged_in):
    assert [r["place_id"] for r in _filtered(logged_in, min_reviews=50)["results"]] == ["F1", "F6"]
    assert [r["place_id"] for r in _filtered(logged_in, max_reviews=10)["results"]] == ["F2", "F7"]
    assert [r["place_id"] for r in _filtered(logged_in, min_rating=4.0)["results"]] == ["F1", "F6"]
    assert [r["place_id"] for r in _filtered(logged_in, max_rating=4.0)["results"]] == ["F2", "F6"]
    combined = _filtered(logged_in, website_availability="no_website", min_reviews=50, max_reviews=100, min_rating=4.0, max_rating=4.5)
    assert [r["place_id"] for r in combined["results"]] == ["F1"]
    assert [r["place_id"] for r in _filtered(logged_in, website_availability="no_website", max_reviews=0)["results"]] == ["F7"]
    assert _filtered(logged_in, min_rating=5)["results"] == []
    _filtered(logged_in, min_rating=4.6)
    assert calls[-2]["minRating"] == 4.5


def test_business_status_modes_and_missing_status(logged_in):
    operational = _filtered(logged_in)
    assert [r["place_id"] for r in operational["results"]] == ["F1", "F2", "F6", "F7"]
    temporary = _filtered(logged_in, business_status="include_temporary")
    assert [r["place_id"] for r in temporary["results"]] == ["F1", "F2", "F3", "F6", "F7"]
    all_except_permanent = _filtered(logged_in, business_status="all")
    assert [r["place_id"] for r in all_except_permanent["results"]] == ["F1", "F2", "F3", "F5", "F6", "F7", "F8"]
    assert next(r for r in all_except_permanent["results"] if r["place_id"] == "F5")["business_status"] == "UNKNOWN"
    assert next(r for r in all_except_permanent["results"] if r["place_id"] == "F6")["website_availability"] == "unknown"


def test_filter_validation_pagination_and_quota_errors(logged_in):
    base = {"category": "Filter Fixture", "location": "Bengaluru"}
    for invalid in (
        {"min_reviews": 51, "max_reviews": 50}, {"min_rating": 4.6, "max_rating": 4.5},
        {"min_reviews": -1}, {"max_rating": 5.1}, {"website_availability": "none"},
    ):
        assert logged_in.post("/api/search", json={**base, **invalid}).status_code == 422
    first = _filtered(logged_in, max_pages=1)
    assert first["next_page_token"] == "FILTER_PAGE_2"
    assert first["candidates_examined"] == 4 and first["matched_count"] == 2
    second = _filtered(logged_in, max_pages=1, page_token=first["next_page_token"])
    assert second["candidates_examined"] == 5 and second["matched_count"] == 3
    assert second["next_page_token"] is None
    quota = logged_in.post("/api/search", json={"category": "Quota Fixture", "location": "Bengaluru"})
    assert quota.status_code == 429 and "quota" in quota.json()["detail"].lower()


def test_filtered_prospect_can_be_saved_and_linked_to_crm(logged_in):
    result = _filtered(logged_in, website_availability="no_website", min_reviews=50, max_reviews=100, min_rating=4.0)
    ids = [item["place_id"] for item in result["results"]]
    assert ids == ["F1"]
    assert result["results"][0]["company_id"] is None
    saved = logged_in.post("/api/leads", json={"place_ids": ids}).json()
    assert saved["added"] == 1 and saved["skipped"] == 0 and saved["records"][0]["company_id"] is None
    assert logged_in.get("/api/crm/places/status?place_id=F1").json() == {"isSavedToCRM": False, "crmCompanyId": None}
    assert _filtered(logged_in, website_availability="no_website", min_reviews=50, max_reviews=100, min_rating=4.0)["results"][0]["company_id"] is None
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": ids[0]})
    assert linked.status_code == 201 and linked.json()["place_id"] == "F1"
    assert linked.json()["name"] == ""  # Google content was not copied to permanent CRM storage.
    assert logged_in.get("/api/crm/places/status?place_id=F1").json() == {"isSavedToCRM": True, "crmCompanyId": linked.json()["id"]}
    assert _filtered(logged_in, website_availability="no_website", min_reviews=50, max_reviews=100, min_rating=4.0)["results"][0]["company_id"] == linked.json()["id"]


def test_database_errors_are_reported_as_service_unavailable(logged_in):
    def unavailable_db():
        raise OperationalError("SELECT 1", {}, Exception("database offline"))
        yield

    app.dependency_overrides[get_db] = unavailable_db
    try:
        response = logged_in.post("/api/leads", json={"place_ids": ["A1"]})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Database is unavailable. Check DATABASE_URL and run the database migrations."
    }


def test_save_dedupe_notes_list_export_delete(logged_in):
    client = logged_in
    first_save = client.post("/api/leads", json={"place_ids": ["A1", "B2", "A1"]}).json()
    second_save = client.post("/api/leads", json={"place_ids": ["A1", "C3"]}).json()
    assert (first_save["added"], first_save["skipped"]) == (2, 0)
    assert (second_save["added"], second_save["skipped"]) == (1, 1)
    assert len(first_save["records"]) == 2 and first_save["records"][0]["company_id"] is None and second_save["records"][0]["company_id"] is None
    listing = client.get("/api/leads").json()
    assert listing["total"] == 3
    first = listing["items"][0]
    assert "place" not in first and not urls
    details = client.post("/api/leads/details", json={"lead_ids": [row["id"] for row in listing["items"]]}).json()["items"]
    assert details[0]["place"]["name"] == "Bright Teeth"
    assert details[2]["place"]["rating"] == 4.6
    assert details[2]["place"]["review_count"] == 1234
    client.patch(f"/api/leads/{first['id']}", json={"notes": "call Monday"})
    assert client.get("/api/leads?q=monday").json()["total"] == 1

    csv_r = client.post("/api/export", json={"format": "csv", "scope": "saved"})
    exported = list(csv.DictReader(io.StringIO(csv_r.content.decode("utf-8-sig"))))
    assert list(exported[0]) == COLUMNS
    assert any(row["Lead Notes"] == "call Monday" for row in exported)
    assert all(not row["Business Name"] and not row["Rating (independent source)"] for row in exported)
    assert csv_r.headers["x-export-count"] == "3"

    x = client.post("/api/export", json={"format": "xlsx", "scope": "selected", "place_ids": ["A1"]})
    ws = load_workbook(io.BytesIO(x.content)).active
    assert [c.value for c in ws[1]] == COLUMNS and ws.max_row == 2

    assert client.post("/api/export", json={"format": "csv", "scope": "selected"}).status_code == 400
    ids = [i["id"] for i in listing["items"]]
    assert client.post("/api/leads/bulk-delete", json={"ids": ids[:2]}).json() == {"deleted": 2}
    assert client.delete(f"/api/leads/{ids[2]}").json() == {"deleted": 1}
    assert client.get("/api/leads/ids").json() == {"place_ids": []}


def test_stale_place_flagged(logged_in):
    client = logged_in
    client.post("/api/leads", json={"place_ids": ["ZZ"]})
    lead_id = client.get("/api/leads").json()["items"][0]["id"]
    item = client.post("/api/leads/details", json={"lead_ids": [lead_id]}).json()["items"][0]
    assert item["stale"] is True and item["place"] is None


def test_live_details_are_bounded_deduplicated_and_authorized(logged_in):
    saved = logged_in.post("/api/leads", json={"place_ids": ["A1", "B2"]}).json()["records"]
    lead_id = saved[0]["lead_id"]
    urls.clear()
    assert logged_in.post("/api/leads/details", json={"lead_ids": list(range(1, 12))}).status_code == 422
    assert logged_in.post("/api/leads/details", json={"lead_ids": [lead_id, 999999]}).status_code == 404
    assert not urls
    result = logged_in.post("/api/leads/details", json={"lead_ids": [lead_id, lead_id]})
    assert result.status_code == 200
    assert len(result.json()["items"]) == 1
    assert result.json()["items"][0]["requested_place_id"] == "A1"
    assert result.json()["items"][0]["place"]["name"] == "Smile Dental"
    assert len(urls) == 1
    logged_in.post("/api/auth/logout")
    assert logged_in.post("/api/leads/details", json={"lead_ids": [lead_id]}).status_code == 401
    assert len(urls) == 1


def test_upstream_detail_errors_are_reported(logged_in):
    client = logged_in
    client.post("/api/leads", json={"place_ids": ["ERR"]})
    lead_id = client.get("/api/leads").json()["items"][0]["id"]
    response = client.post("/api/leads/details", json={"lead_ids": [lead_id]})
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["requested_place_id"] == "ERR" and item["place"] is None
    assert item["error_status"] == 502 and "temporary failure" in item["error"]


def test_live_detail_batch_returns_success_stale_and_error_independently(logged_in):
    records = logged_in.post("/api/leads", json={"place_ids": ["A1", "ERR", "ZZ", "B2"]}).json()["records"]
    response = logged_in.post("/api/leads/details", json={"lead_ids": [row["lead_id"] for row in records]})
    assert response.status_code == 200
    items = {row["requested_place_id"]: row for row in response.json()["items"]}
    assert items["A1"]["place"]["name"] == "Smile Dental"
    assert items["B2"]["place"]["name"] == "Care Clinic"
    assert items["ERR"]["error_status"] == 502 and items["ERR"]["place"] is None
    assert items["ZZ"]["stale"] is True and items["ZZ"]["place"] is None
    assert len(urls) == 4


def test_place_id_path_is_encoded_and_bad_google_json_is_reported(logged_in):
    client = logged_in
    client.post("/api/leads", json={"place_ids": ["a/b?c"]})
    lead_id = client.get("/api/leads").json()["items"][0]["id"]
    assert client.post("/api/leads/details", json={"lead_ids": [lead_id]}).status_code == 200
    assert "%2F" in urls[-1] and "%3F" in urls[-1]

    with SessionLocal() as db:
        db.execute(delete(Lead))
        db.add(Lead(place_id="MAL", notes=""))
        db.commit()
    lead_id = client.get("/api/leads").json()["items"][0]["id"]
    response = client.post("/api/leads/details", json={"lead_ids": [lead_id]})
    assert response.status_code == 200
    assert response.json()["items"][0]["error"] == "Google Places returned an invalid response."


def test_exports_neutralize_spreadsheet_formulas_and_encode_links():
    data = [{"Google Place ID": "=2+2", "Google Maps URL": maps_link("=2+2"), "Lead Notes": "@SUM(1,1)", "Business Phone Number": "012345"}]
    csv_text = to_csv(data).decode("utf-8-sig")
    assert "'=2+2" in csv_text and "'@SUM(1,1)" in csv_text
    assert "'012345" in csv_text

    sheet = load_workbook(io.BytesIO(to_xlsx(data))).active
    assert sheet.cell(2, COLUMNS.index("Google Place ID") + 1).data_type == "s"
    assert sheet.cell(2, COLUMNS.index("Lead Notes") + 1).data_type == "s"
    assert maps_link("a/b+c").endswith("query_place_id=a%2Fb%2Bc")


def _export_csv(client, **payload):
    response = client.post("/api/export", json={"format": "csv", **payload})
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))), response


def test_saved_export_joins_independent_company_and_multiple_contacts(logged_in):
    client = logged_in
    linked = client.post("/api/leads", json={"place_ids": ["A1"]}).json()["records"][0]
    company_id = client.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()["id"]
    company_name = 'Al Noor, "Dental"\nStudio'
    changed = client.patch(f"/api/crm/companies/{company_id}", json={
        "name": company_name, "industry": "Healthcare", "website": "https://independent.example",
        "email": "office@independent.example", "phone": "0123456789",
        "contact_data_source": "Provided by the business for CRM use", "address": "12 Main Street",
        "profile_data_source": "RDS onboarding questionnaire", "category": "Dental clinic",
        "website_status": "listed", "rating": 4.2, "reviews_count": 35,
        "operating_status": "OPERATIONAL", "metrics_data_source": "RDS licensed customer survey",
        "city": "Dubai", "state": "Dubai", "country": "UAE", "tags": "priority, dental",
        "notes": "Company-owned note",
    })
    assert changed.status_code == 200, changed.text
    one = client.post("/api/crm/contacts", json={"company_id": company_id, "first_name": "Léa", "last_name": "Khan", "email": "lea@independent.example", "phone": "+971 50 123 4567", "job_title": "Owner", "notes": "Call after 2pm", "data_source": "Customer-provided contact card"}).json()
    two = client.post("/api/crm/contacts", json={"company_id": company_id, "first_name": "Omar", "phone": "+971 50 000 0002"}).json()
    client.patch(f"/api/leads/{linked['lead_id']}", json={"notes": "Follow up, Thursday\nnext week"})
    with SessionLocal() as db:
        db.add(EmailMessage(contact_id=one["id"], company_id=company_id, sender="rds@example.com",
                            recipient="lea@independent.example", subject="Hello", body="Hi",
                            status="sent", sent_at=datetime(2026, 11, 20, 10, 30, tzinfo=timezone.utc)))
        db.add(CRMTask(title="Call Léa", company_id=company_id, contact_id=one["id"],
                       due_at=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)))
        db.commit()
    rows, response = _export_csv(client, scope="saved")
    assert len(rows) == 1  # One business per saved-lead row; contacts export separately.
    assert response.headers["x-export-count"] == "1"
    assert all(row["Business Name"] == company_name and row["Industry"] == "Healthcare" for row in rows)
    assert all(row["Business Email"] == "office@independent.example" for row in rows)
    assert all(row["Business Profile Data Source"] == "RDS onboarding questionnaire" for row in rows)
    assert all(row["Business Phone Number"] == "'0123456789" for row in rows)
    assert all(row["Lead Notes"] == "Follow up, Thursday\nnext week" for row in rows)
    assert all(row["Notes"] == "Follow up, Thursday\nnext week" for row in rows)
    assert rows[0]["Business Category"] == "Dental clinic"
    assert rows[0]["Website Status"] == "Website Listed"
    assert rows[0]["Rating (independent source)"] == "4.2"
    assert rows[0]["Reviews Count (independent source)"] == "35"
    assert rows[0]["Business Operating Status"] == "OPERATIONAL"
    lea_row = rows[0]
    assert lea_row["Contact ID"] == str(one["id"])
    assert lea_row["Contact Full Name"] == "Léa Khan"
    assert lea_row["Contact Data Source"] == "Customer-provided contact card"
    assert lea_row["Contact Phone"] == "'+971 50 123 4567"
    assert lea_row["Last Contacted"] == "2026-11-20T10:30:00Z"
    assert lea_row["Next Follow-up Date"] == "2026-12-01T09:00:00Z"
    contact_rows, _ = _export_csv(client, scope="contacts")
    assert len(contact_rows) == 3
    assert next(row for row in contact_rows if row["Contact ID"] == str(two["id"]))["Contact Email"] == ""
    xlsx = client.post("/api/export", json={"format": "xlsx", "scope": "saved_selected", "lead_ids": [linked["lead_id"]]})
    assert xlsx.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx.content)).active
    assert sheet.max_row == 2
    assert sheet.cell(2, COLUMNS.index("Business Phone Number") + 1).value == "0123456789"
    assert sheet.cell(2, COLUMNS.index("Business Phone Number") + 1).data_type == "s"
    assert sheet.cell(2, COLUMNS.index("Rating (independent source)") + 1).value == 4.2
    assert sheet.cell(2, COLUMNS.index("Reviews Count (independent source)") + 1).value == 35


def test_existing_place_company_resolves_exact_authorized_import_without_copying_google(logged_in):
    saved = logged_in.post("/api/leads", json={"place_ids": ["SWAMI"]}).json()["records"][0]
    company = logged_in.post("/api/crm/companies/from-place", json={"place_id": "SWAMI"}).json()
    with SessionLocal() as db:
        dataset = ImportDataset(provider="authorized_import", name="Client directory", source_label="RDS licensed directory",
                                imported_by="admin", rights_statement="Independent storage and export rights",
                                storage_permitted=True, export_permitted=True, outreach_permitted=False)
        db.add(dataset)
        db.flush()
        db.add(ImportedBusiness(dataset_id=dataset.id, source_row=2, identity_key="owned:swami",
                                company_id=company["id"], name="Independent Dental Studio", phone="086682 28045",
                                website="https://independent.example", website_status="listed",
                                category="Dental clinic", address="12 Independent Road", city="Nagpur",
                                state="Maharashtra", country="India", rating=4.7, reviews_count=78,
                                operating_status="OPERATIONAL"))
        # A coincidentally similar name must never be matched without an exact ID.
        db.add(ImportedBusiness(dataset_id=dataset.id, source_row=3, identity_key="owned:other",
                                name="Independent Dental Studio", phone="9999999999", city="Nagpur"))
        db.commit()
    page = logged_in.get("/api/leads?limit=25").json()
    assert page["items"][0]["authorized_details"]["name"] == "Independent Dental Studio"
    assert logged_in.get("/api/leads?q=Independent%20Dental").json()["total"] == 1
    assert _export_csv(logged_in, scope="saved", q="Independent Dental")[0][0]["Business Name"] == "Independent Dental Studio"
    workspace = logged_in.get("/api/crm/workspace?limit=25").json()
    assert workspace["items"][0]["authorized_details"]["name"] == "Independent Dental Studio"
    assert logged_in.get("/api/crm/workspace?q=Independent").json()["total"] == 1
    assert _export_csv(logged_in, scope="companies", q="Independent")[0][0]["Business Name"] == "Independent Dental Studio"
    profile = logged_in.get(f"/api/crm/companies/{company['id']}").json()
    assert profile["resolved_details"]["name"]["value"] == "Independent Dental Studio"
    assert profile["resolved_details"]["name"]["exportable"] is True
    assert profile["outreach_name"] == ""  # Export rights do not imply outreach rights.
    template = next(item for item in logged_in.get("/api/crm/templates").json()
                    if item["name"] == "Website Development Introduction")
    generic = logged_in.post("/api/crm/templates/preview", json={"company_id": company["id"],
                                                                    "template_id": template["id"]}).json()
    assert "Independent Dental Studio" not in generic["subject"]
    with SessionLocal() as db:
        record = db.scalar(select(ImportDataset).where(ImportDataset.name == "Client directory"))
        record.outreach_permitted = True
        db.commit()
    personalized = logged_in.post("/api/crm/templates/preview", json={"company_id": company["id"],
                                                                         "template_id": template["id"]}).json()
    assert "Independent Dental Studio" in personalized["subject"]
    assert "Hello Independent Dental Studio Team" in personalized["body"]
    contact = logged_in.post("/api/crm/contacts", json={"company_id": company["id"],
                                                          "first_name": "Ravi", "email": "ravi@independent.example"}).json()
    contact_profile = logged_in.get(f"/api/crm/contacts/{contact['id']}").json()
    assert contact_profile["company"]["display_name"] == "Independent Dental Studio"
    assert contact_profile["company"]["outreach_name"] == "Independent Dental Studio"
    rows, response = _export_csv(logged_in, scope="saved_selected", lead_ids=[saved["lead_id"]])
    assert response.headers["x-export-count"] == "1"
    row = rows[0]
    assert row["Business Name"] == "Independent Dental Studio"
    assert row["Contact Number"] == "086682 28045"
    assert row["Website URL"] == "https://independent.example"
    assert row["Full Address"] == "12 Independent Road"
    assert (row["City"], row["State / Region"], row["Country"]) == ("Nagpur", "Maharashtra", "India")
    assert (row["Rating"], row["Reviews Count"]) == ("4.7", "78")
    sources = json.loads(row["Business Field Sources"])
    assert sources["name"]["provider"] == "RDS licensed directory"
    workbook = load_workbook(io.BytesIO(logged_in.post("/api/export", json={"format": "xlsx", "scope": "saved_selected",
                                                                               "lead_ids": [saved["lead_id"]]}).content)).active
    assert workbook.cell(2, COLUMNS.index("Business Name") + 1).value == "Independent Dental Studio"
    assert workbook.cell(2, COLUMNS.index("Contact Number") + 1).value == "086682 28045"
    assert workbook.cell(2, COLUMNS.index("Rating") + 1).value == 4.7
    assert workbook.cell(2, COLUMNS.index("Website URL") + 1).hyperlink.target == "https://independent.example"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Company)) == 1
        assert db.get(Company, company["id"]).name == ""  # Resolution never persists Google or import data implicitly.


def test_saved_export_matches_only_exact_place_id_and_respects_source_rights(logged_in):
    logged_in.post("/api/leads", json={"place_ids": ["A1", "B2"]})
    with SessionLocal() as db:
        allowed = ImportDataset(provider="authorized_import", name="Allowed", source_label="Owned spreadsheet",
                                imported_by="admin", rights_statement="Owned and exportable",
                                storage_permitted=True, export_permitted=True, outreach_permitted=False)
        restricted = ImportDataset(provider="authorized_import", name="Restricted", source_label="Restricted spreadsheet",
                                   imported_by="admin", rights_statement="No export permission",
                                   storage_permitted=True, export_permitted=False, outreach_permitted=False)
        db.add_all([allowed, restricted]); db.flush()
        db.add_all([
            ImportedBusiness(dataset_id=allowed.id, source_row=2, identity_key="a1", place_id="A1",
                             name="Owned A1", phone="+91 1234567890", address="One Road"),
            ImportedBusiness(dataset_id=restricted.id, source_row=2, identity_key="b2", place_id="B2",
                             name="Restricted B2", phone="9999999999"),
        ]); db.commit()
    rows, _ = _export_csv(logged_in, scope="saved")
    by_place = {row["Google Place ID"]: row for row in rows}
    assert by_place["A1"]["Business Name"] == "Owned A1"
    assert by_place["B2"]["Business Name"] == "" and by_place["B2"]["Contact Number"] == ""
    preview = logged_in.post("/api/export/preview", json={"scope": "saved", "format": "csv"}).json()
    assert (preview["total"], preview["with_business_name"], preview["identifier_only"]) == (2, 1, 1)


def test_companies_filtered_export_matches_workspace_filters(logged_in):
    for name, category, city, status in (("Alpha", "Dental", "Nagpur", "Interested"),
                                        ("Beta", "Salon", "Mumbai", "New")):
        created = logged_in.post("/api/crm/companies", json={"name": name, "category": category, "city": city,
                                                               "profile_data_source": "RDS client intake"}).json()
        assert logged_in.patch(f"/api/crm/workspace/{created['id']}/status", json={"sales_status": status}).status_code == 200
    params = "category=Dental&city=Nagpur&sales_status=Interested"
    workspace = logged_in.get(f"/api/crm/workspace?{params}").json()
    rows, _ = _export_csv(logged_in, scope="companies", category="Dental", city="Nagpur", sales_status="Interested")
    assert workspace["total"] == len(rows) == 1 and rows[0]["Business Name"] == "Alpha"


def test_export_filters_selected_records_and_pagination_without_google_hydration(logged_in):
    client = logged_in
    for index in range(31):
        company = client.post("/api/crm/companies", json={"name": f"Client {index:02d}", "city": "Dubai" if index < 30 else "Abu Dhabi"}).json()
        with SessionLocal() as db:
            db.add(Lead(place_id=f"TEST-{index}", company_id=company["id"], notes=f"Own note {index}"))
            db.commit()
    before = len(urls)
    rows, _ = _export_csv(client, scope="saved", q="Dubai")
    assert len(rows) == 30 and all(row["City"] == "Dubai" for row in rows)
    assert len(urls) == before  # Export never calls Google Place Details.
    listing = client.get("/api/leads?limit=25&q=Dubai").json()
    assert listing["total"] == 30 and len(listing["items"]) == 25
    selected_ids = [listing["items"][0]["id"], listing["items"][0]["id"]]
    selected, _ = _export_csv(client, scope="saved_selected", lead_ids=selected_ids)
    assert len(selected) == 1 and selected[0]["Lead ID"] == str(selected_ids[0])
    result_rows, _ = _export_csv(client, scope="results", place_ids=["B2", "TEST-0", "B2"])
    assert [row["Google Place ID"] for row in result_rows] == ["B2", "TEST-0"]
    assert result_rows[0]["Business Name"] == "" and result_rows[1]["Business Name"] == "Client 00"


def test_explicit_google_sourced_crm_fields_are_withheld(logged_in):
    logged_in.post("/api/leads", json={"place_ids": ["A1"]})
    company_id = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()["id"]
    changed = logged_in.patch(f"/api/crm/companies/{company_id}", json={
        "name": "Copied listing name", "website": "https://copied.example", "city": "Copied city",
        "profile_data_source": "Google Places API", "email": "copied@example.com",
        "contact_data_source": "Google Maps",
    })
    assert changed.status_code == 422
    # Simulate data copied before source validation existed; it still must not export.
    with SessionLocal() as db:
        row = db.get(Company, company_id)
        row.name, row.website, row.city, row.profile_data_source = "Copied listing name", "https://copied.example", "Copied city", "Google Places API"
        row.email, row.contact_data_source = "copied@example.com", "Google Maps"
        db.commit()
    logged_in.post("/api/crm/contacts", json={"company_id": company_id, "first_name": "Copied person",
                                                   "email": "copied-person@example.com", "data_source": "Google Maps"})
    rows, _ = _export_csv(logged_in, scope="saved")
    assert rows and all(row["Google Place ID"] == "A1" for row in rows)
    assert all(not row["Business Name"] and not row["Website URL"] and not row["City"] for row in rows)
    assert all(not row["Business Email"] and not row["Contact Email"] for row in rows)
    assert all(row["Business Profile Data Source"] == "Google Places API" for row in rows)


def test_export_restricts_crm_data_to_visible_sales_records(logged_in):
    owner = logged_in
    other = owner.post("/api/crm/companies", json={"name": "Owner Private", "email": "private@example.com", "contact_data_source": "Owner supplied"}).json()
    owner.post("/api/crm/users", json={"username": "seller", "password": "LongTeamPassword123!", "role": "sales_executive"})
    owner.post("/api/auth/logout")
    assert owner.post("/api/auth/login", json={"username": "seller", "password": "LongTeamPassword123!"}).status_code == 200
    mine = owner.post("/api/crm/companies", json={"name": "Seller Client"}).json()
    own_rows, _ = _export_csv(owner, scope="companies")
    assert [row["Business Name"] for row in own_rows] == ["Seller Client"]
    assert owner.post("/api/export", json={"format": "csv", "scope": "companies_selected", "company_ids": [other["id"]]}).status_code == 400
    assert owner.post("/api/export", json={"format": "csv", "scope": "companies_selected", "company_ids": [mine["id"]]}).status_code == 200
    owner.post("/api/auth/logout")
    owner.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    private_contact = owner.post("/api/crm/contacts", json={"company_id": mine["id"], "first_name": "Private", "email": "person-private@example.com", "assigned_to": "admin"}).json()
    assert private_contact["assigned_to"] == "admin"
    owner.post("/api/auth/logout")
    owner.post("/api/auth/login", json={"username": "seller", "password": "LongTeamPassword123!"})
    seller_rows, _ = _export_csv(owner, scope="companies_selected", company_ids=[mine["id"]])
    assert len(seller_rows) == 1 and seller_rows[0]["Contact Email"] == ""
    assert owner.post("/api/auth/logout").status_code == 200
    assert owner.post("/api/export", json={"format": "csv", "scope": "companies"}).status_code == 401


def test_crm_place_link_dedupes_without_storing_google_content(logged_in):
    first = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"})
    assert first.status_code == 201
    assert first.json()["name"] == "" and first.json()["place_id"] == "A1"
    second = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"})
    assert second.json()["id"] == first.json()["id"]
    assert len(logged_in.get("/api/crm/companies").json()) == 1
    with SessionLocal() as db:
        row = db.get(Company, first.json()["id"])
        assert row.website == "" and row.phone == "" and row.address == ""


def test_bookmarks_remain_distinct_from_crm_and_conversion_reuses_company(logged_in):
    first = logged_in.post("/api/leads", json={"place_ids": ["A1", "B2"]}).json()
    assert first["added"] == 2
    assert all(record["company_id"] is None and record["contact_id"] is None for record in first["records"])
    repeated = logged_in.post("/api/leads", json={"place_ids": ["A1", "B2"]}).json()
    assert repeated["added"] == 0 and repeated["skipped"] == 2
    assert repeated["records"] == first["records"]
    assert logged_in.get("/api/crm/companies").json() == []
    assert all(item["company_id"] is None for item in logged_in.get("/api/leads").json()["items"])
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()
    assert logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()["id"] == linked["id"]
    quick_overview = logged_in.get("/api/crm/prospects").json()
    assert all(item["live_place"] is None for item in quick_overview["items"])
    assert not urls
    overview = logged_in.get("/api/crm/prospects?include_live=true").json()
    assert overview["total"] == 1
    dental = next(row for row in overview["items"] if row["place_id"] == "A1")
    assert dental["live_place"]["name"] == "Smile Dental"
    assert dental["live_place"]["phone"] == "080 1234 5678"
    assert dental["live_place"]["category"] == "Dental clinic"
    assert dental["live_place"]["city"] == "Bengaluru"
    detail = logged_in.get(f"/api/crm/companies/{dental['id']}").json()
    assert detail["live_place"]["rating"] == 4.6
    assert detail["live_place"]["review_count"] == 1234
    assert detail["live_place"]["business_status"] == "OPERATIONAL"
    assert detail["live_place"]["address"] == "HSR Layout, Bengaluru"
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Contact.id))) == 0
        assert all(not row.name and not row.phone and not row.website and not row.address for row in db.scalars(select(Company)))
        assert db.scalar(select(func.count(Company.id))) == 1
        assert next(row for row in db.scalars(select(Lead)) if row.place_id == "B2").company_id is None


def test_independent_company_details_create_one_business_contact_and_preserve_manual_edits(logged_in):
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()
    company_id = linked["id"]
    assert logged_in.patch(f"/api/crm/companies/{company_id}", json={"phone": "+971555000001"}).status_code == 422
    changed = logged_in.patch(f"/api/crm/companies/{company_id}", json={"email": "hello@independent.example", "phone": "+971555000001", "contact_data_source": "Provided directly by the business with permission"})
    assert changed.status_code == 200
    contacts = logged_in.get(f"/api/crm/contacts?company_id={company_id}").json()
    assert len(contacts) == 1
    contact = contacts[0]
    assert contact["contact_type"] == "business" and contact["first_name"] == ""
    assert (contact["email"], contact["phone"], contact["consent"], contact["whatsapp_consent"]) == ("hello@independent.example", "+971555000001", False, False)
    saved = logged_in.post("/api/leads", json={"place_ids": ["A1"]}).json()
    assert saved["records"][0]["contact_id"] == contact["id"]
    logged_in.patch(f"/api/crm/contacts/{contact['id']}", json={"phone": "+971555000099"})
    logged_in.patch(f"/api/crm/companies/{company_id}", json={"phone": "+971555000002"})
    assert logged_in.get(f"/api/crm/contacts/{contact['id']}").json()["phone"] == "+971555000099"
    assert logged_in.post("/api/leads", json={"place_ids": ["A1"]}).json()["records"][0]["contact_id"] == contact["id"]
    assert len(logged_in.get(f"/api/crm/contacts?company_id={company_id}").json()) == 1


@pytest.mark.parametrize("field,value", [("email", "business@independent.example"), ("phone", "+971555000123")])
def test_phone_or_email_alone_creates_business_contact(logged_in, field, value):
    place_id = f"independent-{field}"
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": place_id}).json()
    changed = logged_in.patch(f"/api/crm/companies/{linked['id']}", json={field: value, "contact_data_source": "Customer provided this directly with permission"})
    assert changed.status_code == 200
    contact = logged_in.get(f"/api/crm/contacts?company_id={linked['id']}").json()[0]
    assert contact[field] == value and contact["first_name"] == ""
    assert logged_in.post("/api/leads", json={"place_ids": [place_id]}).json()["records"][0]["contact_id"] == contact["id"]


def test_personalized_email_and_whatsapp_previews_use_names_and_fallbacks(logged_in):
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()
    company_id = linked["id"]
    templates = logged_in.get("/api/crm/templates").json()
    email = next(row for row in templates if row["name"] == "Website Development Introduction")
    whatsapp = next(row for row in templates if row["name"] == "WhatsApp Business Introduction")
    fallback = logged_in.post("/api/crm/templates/preview", json={"company_id": company_id, "template_id": email["id"]})
    assert fallback.status_code == 200
    assert "Smile Dental" not in fallback.json()["subject"]
    assert "Hello," in fallback.json()["body"]
    assert "{{" not in fallback.json()["body"]
    logged_in.patch(f"/api/crm/companies/{company_id}", json={"name": "Royal Cafe", "profile_data_source": "Business owner provided name"})
    personalized = logged_in.post("/api/crm/templates/preview", json={"company_id": company_id, "template_id": email["id"]}).json()
    assert "Royal Cafe" in personalized["subject"] and "Hello Royal Cafe Team," in personalized["body"]
    assert logged_in.post("/api/crm/contacts", json={"company_id": company_id, "first_name": "Ahmed", "whatsapp": "+971555000001", "whatsapp_consent": True}).status_code == 422
    contact = logged_in.post("/api/crm/contacts", json={"company_id": company_id, "first_name": "Ahmed", "email": "ahmed@independent.example", "whatsapp": "+971555000001", "consent": True, "whatsapp_consent": True, "whatsapp_consent_note": "Ahmed opted in on our website form"}).json()
    assert contact["whatsapp_consent"] is True and contact["whatsapp_consent_note"]
    with SessionLocal() as db:
        assert db.scalar(select(Lead.contact_id).where(Lead.place_id == "A1")) == contact["id"]
    named = logged_in.post("/api/crm/templates/preview", json={"contact_id": contact["id"], "template_id": email["id"]}).json()
    assert "Hello Ahmed," in named["body"] and "Royal Cafe" in named["body"]
    wa = logged_in.post("/api/crm/templates/preview", json={"contact_id": contact["id"], "template_id": whatsapp["id"]}).json()
    assert wa["channel"] == "whatsapp" and wa["recipient"] == "+971555000001" and "Ahmed" in wa["body"]
    assert logged_in.post("/api/crm/emails/send", json={"contact_id": contact["id"], "template_id": whatsapp["id"], "subject": "Wrong channel", "body": wa["body"]}).status_code == 422
    custom = logged_in.post("/api/crm/templates", json={"name": "Unknown field", "channel": "whatsapp", "body": "Hello {{contact.nickname}}"}).json()
    assert logged_in.post("/api/crm/templates/preview", json={"contact_id": contact["id"], "template_id": custom["id"]}).status_code == 422


def test_salon_templates_use_independent_crm_name_and_metrics_need_source(logged_in):
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": "A1"}).json()
    company_id = linked["id"]
    assert logged_in.patch(f"/api/crm/companies/{company_id}", json={"rating": 4.5}).status_code == 422
    assert logged_in.patch(f"/api/crm/companies/{company_id}", json={"rating": 4.5, "metrics_data_source": "Google Maps"}).status_code == 422
    changed = logged_in.patch(f"/api/crm/companies/{company_id}", json={
        "name": "KK Salons", "category": "Salon", "profile_data_source": "Business owner interview",
        "rating": 4.5, "reviews_count": 12, "metrics_data_source": "Licensed survey with export rights",
    })
    assert changed.status_code == 200, changed.text
    templates = logged_in.get("/api/crm/templates").json()
    email = next(template for template in templates if template["name"] == "Salon Website Development")
    whatsapp = next(template for template in templates if template["name"] == "Salon WhatsApp Introduction")
    for template in (email, whatsapp):
        preview = logged_in.post("/api/crm/templates/preview", json={"company_id": company_id, "template_id": template["id"]})
        assert preview.status_code == 200 and "KK Salons" in preview.json()["body"]
        assert "Hello KK Salons Team," in preview.json()["body"]
        assert "{{" not in preview.json()["body"]
    rows, _ = _export_csv(logged_in, scope="companies_selected", company_ids=[company_id])
    assert rows[0]["Rating (independent source)"] == "4.5"
    assert rows[0]["Reviews Count (independent source)"] == "12"


def test_swami_live_fields_are_read_only_until_independent_name_is_recorded(logged_in):
    logged_in.post("/api/leads", json={"place_ids": ["SWAMI"]})
    assert logged_in.get("/api/crm/places/status?place_id=SWAMI").json()["isSavedToCRM"] is False
    linked = logged_in.post("/api/crm/companies/from-place", json={"place_id": "SWAMI"}).json()
    detail = logged_in.get(f"/api/crm/companies/{linked['id']}").json()
    values = detail["resolved_details"]
    assert values["name"]["value"] == "SWAMI DENTAL CLINIC" and values["name"]["read_only"]
    assert values["phone"]["value"] == "086682 28045" and values["phone"]["source"] == "Google Maps live"
    assert values["website_status"]["value"] == "no_website_reported"
    assert values["rating"]["value"] == 4.9 and values["reviews_count"]["value"] == 811
    assert [values[k]["value"] for k in ("city", "state", "country")] == ["Nagpur", "Maharashtra", "India"]
    assert detail["outreach_name"] == "" and detail["name"] == "" and detail["contacts"] == []
    template = next(row for row in logged_in.get("/api/crm/templates").json() if row["name"] == "Website Development Introduction")
    generic = logged_in.post("/api/crm/templates/preview", json={"company_id": linked["id"], "template_id": template["id"]}).json()
    assert "SWAMI" not in generic["subject"] and "Hello," in generic["body"]
    assert logged_in.patch(f"/api/crm/companies/{linked['id']}", json={"name": "SWAMI DENTAL CLINIC"}).status_code == 422
    verified = logged_in.patch(f"/api/crm/companies/{linked['id']}", json={"name": "SWAMI DENTAL CLINIC", "profile_data_source": "Name confirmed by the business owner"})
    assert verified.status_code == 200
    refreshed = logged_in.get(f"/api/crm/companies/{linked['id']}").json()
    assert refreshed["outreach_name"] == "SWAMI DENTAL CLINIC"
    assert refreshed["resolved_details"]["name"]["read_only"] is False
    personalized = logged_in.post("/api/crm/templates/preview", json={"company_id": linked["id"], "template_id": template["id"]}).json()
    assert "SWAMI DENTAL CLINIC" in personalized["subject"]
    assert "Hello SWAMI DENTAL CLINIC Team," in personalized["body"]
    assert "{{" not in personalized["body"]


def test_independent_enrichment_fills_only_missing_fields():
    company = Company(name="Verified name", source="manual", phone="", city="")
    with pytest.raises(ValueError):
        apply_authorized_enrichment(company, EnrichmentResult(profile_source="Google Maps", profile={"city": "Nagpur"}, storage_permitted=True))
    changed = apply_authorized_enrichment(company, EnrichmentResult(
        profile_source="Customer onboarding form", profile={"name": "Overwrite attempt", "city": "Nagpur"},
        contact_source="Business supplied contact number", contact={"phone": "+91 86682 28045"},
        storage_permitted=True,
    ))
    assert changed == {"city", "phone"}
    assert company.name == "Verified name" and company.city == "Nagpur"
    assert company.profile_data_source == "Customer onboarding form"
    assert company.contact_data_source == "Business supplied contact number"
    assert resolve_business_details(company, {"name": "Google listing"})["name"]["value"] == "Verified name"


def test_configured_independent_enrichment_autofills_on_conversion_without_duplicates(logged_in):
    class CustomerDataProvider:
        calls = 0

        def lookup(self, company):
            self.calls += 1
            assert company.place_id == "SWAMI"
            return EnrichmentResult(
                profile_source="Customer onboarding form",
                profile={"name": "SWAMI DENTAL CLINIC", "city": "Nagpur"},
                contact_source="Business supplied contact details with permission",
                contact={"phone": "+91 86682 28045", "email": "office@swami.example"},
                storage_permitted=True,
            )

    provider = CustomerDataProvider()
    app.state.business_enrichment_provider = provider
    try:
        first = logged_in.post("/api/crm/companies/from-place", json={"place_id": "SWAMI"})
        assert first.status_code == 201
        second = logged_in.post("/api/crm/companies/from-place", json={"place_id": "SWAMI"})
        assert second.status_code == 201 and first.json()["id"] == second.json()["id"]
        assert provider.calls == 2
        details = logged_in.get(f"/api/crm/companies/{first.json()['id']}").json()
        assert details["name"] == "SWAMI DENTAL CLINIC" and details["profile_data_source"] == "Customer onboarding form"
        assert details["phone"] == "+91 86682 28045"
        assert len(details["contacts"]) == 1 and details["contacts"][0]["first_name"] == ""
        email = next(row for row in logged_in.get("/api/crm/templates").json() if row["name"] == "Website Development Introduction")
        preview = logged_in.post("/api/crm/templates/preview", json={"company_id": first.json()["id"], "template_id": email["id"]})
        assert preview.status_code == 200 and "SWAMI DENTAL CLINIC" in preview.json()["subject"]
    finally:
        del app.state.business_enrichment_provider


def test_crm_company_contact_deal_task_and_dashboard(logged_in):
    client = logged_in
    company = client.post("/api/crm/companies", json={"name": "Independent Client", "city": "Bengaluru"}).json()
    assert company["assigned_to"] == "admin"
    contact = client.post("/api/crm/contacts", json={"company_id": company["id"], "first_name": "Asha", "email": "asha@example.com", "consent": True}).json()
    assert contact["id"]
    assert client.post("/api/crm/contacts", json={"first_name": "Duplicate", "email": "ASHA@example.com"}).status_code == 409
    stages = client.get("/api/crm/stages").json()
    assert stages[0]["name"] == "New Lead"
    deal = client.post("/api/crm/deals", json={"company_id": company["id"], "contact_id": contact["id"], "title": "Website redesign", "stage_id": stages[0]["id"], "value": 100000, "probability": 50}).json()
    assert deal["value"] == 100000
    won = next(s for s in stages if s["name"] == "Won")
    assert client.post(f"/api/crm/deals/{deal['id']}/move", json={"stage_id": won["id"]}).json()["stage_id"] == won["id"]
    task = client.post("/api/crm/tasks", json={"title": "Send proposal", "company_id": company["id"], "contact_id": contact["id"], "deal_id": deal["id"], "due_at": "2020-01-01T00:00:00Z"}).json()
    assert task["id"]
    assert client.patch(f"/api/crm/tasks/{task['id']}", json={"completed": True}).json()["completed"] is True
    profile = client.get(f"/api/crm/companies/{company['id']}").json()
    assert len(profile["contacts"]) == len(profile["deals"]) == len(profile["tasks"]) == 1
    assert any(a["action"] == "deal.moved" for a in profile["activities"])
    assert client.post("/api/crm/activities", json={"contact_id": contact["id"], "detail": "Asked for a quote"}).status_code == 201
    contact_profile = client.get(f"/api/crm/contacts/{contact['id']}").json()
    assert any(a["detail"] == "Asked for a quote" for a in contact_profile["activities"])
    assert client.patch(f"/api/crm/contacts/{contact['id']}", json={"job_title": "Owner"}).json()["job_title"] == "Owner"
    dashboard = client.get("/api/crm/dashboard").json()
    assert dashboard["companies"] == 1 and dashboard["won_deals"] == 1 and dashboard["tasks_due"] == 0


def test_crm_team_role_and_revocation(logged_in):
    owner = logged_in
    response = owner.post("/api/crm/users", json={"username": "seller", "password": "LongTeamPassword123!", "role": "sales_executive"})
    assert response.status_code == 201
    seller_id = response.json()["id"]
    assert "password_hash" not in response.json()
    owner.post("/api/auth/logout")
    assert owner.post("/api/auth/login", json={"username": "seller", "password": "LongTeamPassword123!"}).status_code == 200
    assert owner.get("/api/crm/me").json() == {"username": "seller", "role": "sales_executive"}
    assert owner.post("/api/crm/users", json={"username": "other", "password": "LongTeamPassword123!", "role": "finance"}).status_code == 403
    assert owner.get("/api/crm/users").status_code == 403
    own_company = owner.post("/api/crm/companies", json={"name": "Owned by seller", "assigned_to": "admin"}).json()
    assert own_company["assigned_to"] == "seller"
    owner.post("/api/auth/logout")
    owner.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    other = owner.post("/api/crm/companies", json={"name": "Owner client"}).json()
    owner.patch(f"/api/crm/users/{seller_id}", json={"active": False})
    owner.post("/api/auth/logout")
    assert owner.post("/api/auth/login", json={"username": "seller", "password": "LongTeamPassword123!"}).status_code == 401
    assert owner.get("/api/crm/companies").status_code == 401
    owner.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    owner.patch(f"/api/crm/users/{seller_id}", json={"active": True})
    owner.post("/api/auth/logout")
    owner.post("/api/auth/login", json={"username": "seller", "password": "LongTeamPassword123!"})
    assert [c["id"] for c in owner.get("/api/crm/companies").json()] == [own_company["id"]]
    assert owner.get(f"/api/crm/companies/{other['id']}").status_code == 404
    assert owner.delete("/api/leads/1").status_code == 403
    assert owner.patch(f"/api/crm/companies/{other['id']}", json={"name": "Not yours"}).status_code == 404


def test_gmail_oauth_template_preview_and_real_send_path(logged_in, monkeypatch):
    client = logged_in
    settings = get_settings()
    monkeypatch.setattr(settings, "google_oauth_client_id", "test-client")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "test-secret")
    monkeypatch.setattr(settings, "integration_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "public_base_url", "http://localhost:5173")
    assert len(client.get("/api/crm/templates").json()) >= 25
    company = client.post("/api/crm/companies", json={"name": "Client Studio"}).json()
    contact = client.post("/api/crm/contacts", json={"company_id": company["id"], "first_name": "Mira", "email": "mira@example.com", "consent": True}).json()
    template = next(t for t in client.get("/api/crm/templates").json() if t["name"] == "Initial introduction")
    no_consent = client.post("/api/crm/contacts", json={"first_name": "No", "email": "no@example.com"}).json()
    assert client.post("/api/crm/emails/send", json={"contact_id": no_consent["id"], "subject": "Hi", "body": "Hello"}).status_code == 422
    preview = client.post("/api/crm/templates/preview", json={"template_id": template["id"], "contact_id": contact["id"]})
    assert preview.status_code == 200
    assert "Mira" in preview.json()["body"] and "Client Studio" in preview.json()["subject"]

    original_client = httpx.Client
    requests = []

    def google_oauth(request):
        requests.append(request)
        if request.url.path == "/token" and b"authorization_code" in request.content:
            return httpx.Response(200, json={"access_token": "test-access", "refresh_token": "test-refresh", "scope": communications.OAUTH_SCOPES})
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "refreshed-access"})
        if request.url.path == "/v1/userinfo":
            return httpx.Response(200, json={"email": "rds@example.com", "email_verified": True})
        if request.url.path.endswith("/messages/send"):
            payload = json.loads(request.content)
            assert payload["raw"]
            return httpx.Response(200, json={"id": "gmail-message-1", "threadId": "gmail-thread-1"})
        return httpx.Response(404)

    monkeypatch.setattr(communications.httpx, "Client", lambda *args, **kwargs: original_client(transport=httpx.MockTransport(google_oauth), **kwargs))
    start = client.get("/api/crm/gmail/start")
    assert start.status_code == 200
    url = start.json()["authorization_url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    callback = client.get("/api/crm/gmail/callback", params={"state": state, "code": "one-time-code"}, follow_redirects=False)
    assert callback.status_code == 303
    assert client.get("/api/crm/gmail/status").json()["email"] == "rds@example.com"
    with SessionLocal() as db:
        stored = db.query(GmailConnection).one()
        assert "test-refresh" not in stored.refresh_token_encrypted
    sent = client.post("/api/crm/emails/send", json={"contact_id": contact["id"], "template_id": template["id"], "subject": preview.json()["subject"], "body": preview.json()["body"]})
    assert sent.status_code == 201
    assert sent.json()["status"] == "sent" and sent.json()["provider_message_id"] == "gmail-message-1"
    assert len(client.get(f"/api/crm/emails?contact_id={contact['id']}").json()) == 1
    assert len(requests) == 4
    assert client.post("/api/crm/gmail/disconnect").json() == {"connected": False}


def test_additive_migrations_preserve_existing_lead(tmp_path, monkeypatch):
    settings = get_settings()
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0001")
    engine = create_engine(url)
    with engine.begin() as conn:
        now = datetime.now(timezone.utc)
        conn.execute(Lead.__table__.insert().values(place_id="existing-place", notes="keep me", created_at=now, updated_at=now))
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        kept = conn.execute(select(Lead.place_id, Lead.notes)).one()
        assert kept == ("existing-place", "keep me")


def test_upgrade_existing_0003_schema_with_saved_leads(tmp_path, monkeypatch):
    """Exercise the real production-shaped path, not current ORM create_all tables."""
    settings = get_settings()
    url = f"sqlite:///{tmp_path / 'old-crm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0003")
    engine = create_engine(url)
    with engine.begin() as conn:
        # Revisions 0002/0003 create tables from metadata; remove later columns
        # to reproduce a database that was actually deployed at 0003.
        for statement in (
            "ALTER TABLE crm_contacts DROP COLUMN contact_type",
            "ALTER TABLE crm_contacts DROP COLUMN whatsapp_consent",
            "ALTER TABLE crm_contacts DROP COLUMN whatsapp_consent_note",
            "ALTER TABLE crm_email_templates DROP COLUMN channel",
            "ALTER TABLE crm_companies DROP COLUMN contact_data_source",
            "ALTER TABLE crm_companies DROP COLUMN profile_data_source",
            "ALTER TABLE crm_contacts DROP COLUMN data_source",
        ):
            conn.exec_driver_sql(statement)
        now = datetime.now(timezone.utc).isoformat()
        conn.exec_driver_sql("INSERT INTO leads (place_id, notes, created_at, updated_at) VALUES (?, ?, ?, ?)", ("old-place", "preserve note", now, now))
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0015"
        assert conn.exec_driver_sql("SELECT place_id, notes FROM leads").one() == ("old-place", "preserve note")
        assert conn.exec_driver_sql("SELECT count(*) FROM leads WHERE company_id IS NOT NULL").scalar_one() == 1
        assert conn.exec_driver_sql("SELECT count(*) FROM crm_companies WHERE place_id = 'old-place'").scalar_one() == 1
        assert conn.exec_driver_sql("SELECT profile_data_source FROM crm_companies WHERE place_id = 'old-place'").scalar_one() == ""
        assert conn.exec_driver_sql("SELECT crm_saved FROM crm_companies WHERE place_id = 'old-place'").scalar_one() == 0


def test_0011_keeps_edited_legacy_company_and_reclassifies_only_empty_shell(tmp_path, monkeypatch):
    settings = get_settings()
    url = f"sqlite:///{tmp_path / 'legacy-shells.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0010")
    engine = create_engine(url)
    with Session(engine) as db:
        empty = Company(place_id="empty-shell", source="Google Maps Place ID", assigned_to="admin")
        edited = Company(place_id="edited-company", source="Google Maps Place ID", assigned_to="admin", name="Verified by user", notes="Keep this")
        db.add_all([empty, edited])
        db.commit()
        empty_id, edited_id = empty.id, edited.id
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE crm_companies DROP COLUMN crm_saved")
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        rows = dict(conn.exec_driver_sql("SELECT id, crm_saved FROM crm_companies WHERE id IN (?, ?)", (empty_id, edited_id)).all())
        assert rows == {empty_id: 0, edited_id: 1}
        assert conn.exec_driver_sql("SELECT count(*) FROM crm_companies").scalar_one() == 2


def test_template_crud_and_finance_permissions(logged_in):
    client = logged_in
    created = client.post("/api/crm/templates", json={"name": "Custom follow-up", "category": "follow-up", "subject": "Hello", "body": "Hi {{contact.first_name}}"})
    assert created.status_code == 201
    template_id = created.json()["id"]
    assert client.patch(f"/api/crm/templates/{template_id}", json={"subject": "Updated"}).json()["subject"] == "Updated"
    copied = client.post(f"/api/crm/templates/{template_id}/duplicate")
    assert copied.status_code == 201 and copied.json()["name"].startswith("Custom follow-up copy")
    assert client.delete(f"/api/crm/templates/{template_id}").json() == {"deleted": 1}
    assert client.delete(f"/api/crm/templates/{copied.json()['id']}").json() == {"deleted": 1}
    assert client.post("/api/crm/users", json={"username": "bookkeeper", "password": "FinancePassword123!", "role": "finance"}).status_code == 201
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "bookkeeper", "password": "FinancePassword123!"}).status_code == 200
    assert client.get("/api/crm/companies").status_code == 200
    assert client.post("/api/crm/companies", json={"name": "Forbidden"}).status_code == 403
    assert client.post("/api/search", json={"category": "Dental", "location": "Bengaluru"}).status_code == 403
    assert client.get("/api/crm/emails").status_code == 403


def test_profile_password_business_and_private_image(logged_in):
    client = logged_in
    assert client.patch("/api/crm/settings/profile", json={"display_name": "Rayyaan", "first_name": "Manaazir", "last_name": "Rayyaan"}).status_code == 200
    assert client.get("/api/crm/settings/profile").json()["display_name"] == "Rayyaan"
    assert client.patch("/api/crm/settings/business", json={"name": "RDS Test", "email": "", "phone": "", "website": "", "address": "", "country": "India", "currency": "INR", "timezone": "Asia/Kolkata", "email_signature": "Regards, RDS", "quotation_branding": "", "proposal_branding": ""}).status_code == 200
    assert client.get("/api/crm/settings/business").json()["name"] == "RDS Test"
    png = b"\x89PNG\r\n\x1a\n" + b"test-image"
    assert client.put("/api/crm/settings/profile/avatar", content=png, headers={"content-type": "image/png"}).status_code == 200
    assert client.get("/api/crm/settings/profile/avatar").content == png
    assert client.put("/api/crm/settings/profile/avatar", content=b"not-image", headers={"content-type": "image/png"}).status_code == 422
    old_cookie = client.cookies.get("rds_session")
    assert client.post("/api/crm/settings/password", json={"current_password": "wrong", "new_password": "NewStrongPassword123", "confirm_password": "NewStrongPassword123"}).status_code == 401
    changed = client.post("/api/crm/settings/password", json={"current_password": TEST_PASSWORD, "new_password": "NewStrongPassword123", "confirm_password": "NewStrongPassword123"})
    assert changed.status_code == 200
    assert client.get("/api/crm/settings/profile").status_code == 200
    client.cookies.clear()
    client.cookies.set("rds_session", old_cookie)
    assert client.get("/api/crm/settings/profile").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "NewStrongPassword123"}).status_code == 200


def test_whatsapp_config_webhook_opt_out_and_default_send_stop(logged_in, monkeypatch):
    client = logged_in
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(get_settings(), "integration_encryption_key", key)
    configured = client.post("/api/crm/whatsapp/configure", json={"meta_business_id": "mb1", "waba_id": "wa1", "phone_number_id": "ph1", "access_token": "test-access-token", "app_secret": "test-app-secret"})
    assert configured.status_code == 200
    token = configured.json()["webhook_verify_token"]
    status = client.get("/api/crm/whatsapp/status").json()
    assert status["configured"] is True and status["access_token_masked"] == "••••••••"
    assert "test-access-token" not in str(status)
    assert status["emergency_stop"] is True and status["production_sending_enabled"] is False
    verify = client.get("/api/crm/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "hello"})
    assert verify.status_code == 200 and verify.text == "hello"
    company = client.post("/api/crm/companies", json={"name": "Customer"}).json()
    contact = client.post("/api/crm/contacts", json={"first_name": "A", "company_id": company["id"], "whatsapp": "+971555000001", "whatsapp_consent": True, "whatsapp_consent_note": "Website form", "whatsapp_consent_at": "2026-11-20T10:00:00Z", "whatsapp_consent_source": "Website form", "whatsapp_consent_scope": "RDS offers", "whatsapp_consent_evidence": "form-123"}).json()
    assert client.post("/api/crm/whatsapp/send-template", json={"client_request_id": "test-request-00001", "contact_id": contact["id"], "template_name": "hello_world"}).status_code == 503
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "ph1"}, "messages": [{"id": "wamid.in1", "from": "971555000001", "type": "text", "text": {"body": "STOP"}}]}}]}]}
    raw = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(b"test-app-secret", raw, hashlib.sha256).hexdigest()
    assert client.post("/api/crm/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": "bad"}).status_code == 403
    received = client.post("/api/crm/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": signature})
    assert received.status_code == 200 and received.json()["processed"] == 1
    assert client.post("/api/crm/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": signature}).json()["processed"] == 0
    assert client.get(f"/api/crm/contacts/{contact['id']}").json()["whatsapp_opted_out"] is True
    history = client.get(f"/api/crm/whatsapp/messages?contact_id={contact['id']}").json()
    assert len(history) == 1 and history[0]["classification"] == "opted_out"
    assert any(task["contact_id"] == contact["id"] for task in client.get("/api/crm/tasks").json())


def test_discovery_campaign_review_queue(logged_in, monkeypatch):
    client = logged_in
    create = client.post("/api/crm/automation/campaigns", json={"name": "Dental discovery", "search": {"category": "Dental", "location": "Bengaluru", "website_availability": "all"}, "max_api_requests": 1, "max_qualifying_leads": 2})
    assert create.status_code == 201
    campaign = create.json()
    assert campaign["enabled"] is False and campaign["mode"] == "manual"
    run = client.post(f"/api/crm/automation/campaigns/{campaign['id']}/run")
    assert run.status_code == 200 and run.json()["api_requests"] == 1 and run.json()["qualified"] == 2
    queue = client.get("/api/crm/automation/prospects").json()
    assert len(queue) == 2 and "name" not in queue[0]
    live = client.get(f"/api/crm/automation/prospects/{queue[0]['id']}/live")
    assert live.status_code == 200 and live.json()["place"]["name"]
    approved = client.post(f"/api/crm/automation/prospects/{queue[0]['id']}/action", json={"action": "approve"})
    assert approved.status_code == 200 and approved.json()["company_id"]
    assert client.get("/api/crm/automation/dashboard").json()["approved_prospects"] == 1
    assert client.get("/api/crm/automation/tick").status_code == 401
    monkeypatch.setattr(get_settings(), "cron_secret", "test-long-cron-secret")
    assert client.patch(f"/api/crm/automation/campaigns/{campaign['id']}/state", json={"enabled": True}).status_code == 200
    assert client.get("/api/crm/automation/tick", headers={"authorization": "Bearer test-long-cron-secret"}).json()["processed"] == 1
    assert client.get("/api/crm/automation/tick", headers={"authorization": "Bearer test-long-cron-secret"}).json()["processed"] == 0


def test_approved_whatsapp_send_is_idempotent_and_status_is_webhook_verified(logged_in, monkeypatch):
    client = logged_in
    monkeypatch.setattr(get_settings(), "integration_encryption_key", Fernet.generate_key().decode())
    assert client.post("/api/crm/whatsapp/configure", json={"waba_id": "wa1", "phone_number_id": "ph1", "access_token": "test-access-token", "app_secret": "test-app-secret"}).status_code == 200
    company = client.post("/api/crm/companies", json={"name": "Opted-in customer"}).json()
    contact = client.post("/api/crm/contacts", json={"first_name": "A", "company_id": company["id"], "whatsapp": "+971555000002", "whatsapp_consent": True, "whatsapp_consent_note": "First-party form", "whatsapp_consent_at": "2026-11-20T10:00:00Z", "whatsapp_consent_source": "First-party form", "whatsapp_consent_scope": "marketing", "whatsapp_consent_evidence": "form-456"}).json()
    assert client.patch("/api/crm/whatsapp/sending-controls", json={"emergency_stop": False, "production_sending_enabled": True}).status_code == 422
    requests = []
    def meta(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer test-access-token"
        if request.method == "GET" and request.url.path.endswith("/ph1"):
            return httpx.Response(200, json={"display_phone_number": "+971555000000", "verified_name": "RDS Test"})
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"name": "hello_world", "language": "en_US", "status": "APPROVED", "category": "MARKETING", "components": [{"type": "BODY", "text": "Hello {{1}}"}]}]})
        return httpx.Response(200, json={"messages": [{"id": "wamid.out1"}]})
    real_client = httpx.Client
    monkeypatch.setattr(whatsapp.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(meta), **kwargs))
    assert client.post("/api/crm/whatsapp/test").status_code == 200
    assert client.patch("/api/crm/whatsapp/sending-controls", json={"emergency_stop": False, "production_sending_enabled": True}).status_code == 200
    unconsented = client.post("/api/crm/contacts", json={"first_name": "B", "company_id": company["id"], "whatsapp": "+971555000003"}).json()
    assert client.post("/api/crm/whatsapp/send-template", json={"client_request_id": "send-test-request-0002", "contact_id": unconsented["id"], "template_name": "hello_world"}).status_code == 422
    assert len(requests) == 1
    body = {"client_request_id": "send-test-request-0001", "contact_id": contact["id"], "template_name": "hello_world", "language": "en_US", "body_parameters": ["A"]}
    sent = client.post("/api/crm/whatsapp/send-template", json=body)
    assert sent.status_code == 201 and sent.json()["status"] == "submitted"
    assert len(requests) == 3
    assert client.post("/api/crm/whatsapp/send-template", json=body).json()["provider_message_id"] == "wamid.out1"
    assert len(requests) == 3
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "ph1"}, "statuses": [{"id": "wamid.out1", "status": "delivered", "timestamp": "123"}]}}]}]}
    raw = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(b"test-app-secret", raw, hashlib.sha256).hexdigest()
    assert client.post("/api/crm/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": signature}).status_code == 200
    history = client.get(f"/api/crm/whatsapp/messages?contact_id={contact['id']}").json()
    assert history[0]["status"] == "delivered"


def test_authorized_import_bulk_discovery_and_real_csv_xlsx_values(logged_in, monkeypatch):
    client = logged_in
    queued = []

    async def enqueue(campaign_id):
        queued.append(campaign_id)

    monkeypatch.setattr(bulk, "_enqueue", enqueue)
    headers = ["Business Name", "Contact Number", "Email", "Website URL", "Website Status",
               "Business Category", "City", "State", "Country", "Full Address", "Rating",
               "Reviews Count", "Business Status", "Google Place ID"]
    values = ["Example Dental Clinic", "+91 9876543210", "hello@example.com", "https://example.com",
              "Listed", "Dental clinic", "Nagpur", "Maharashtra", "India", "12 Main Road, Nagpur",
              "4.8", "250", "Operational", "OWN-1"]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerow(values)
    writer.writerow(["Second Clinic", "0990001111", "", "", "Not Listed", "Dental clinic", "Pune",
                     "Maharashtra", "India", "22 Side Road, Pune", "", "", "Operational", "OWN-2"])
    writer.writerow(values)  # same strong identity: skipped, not exported twice
    params = {"name": "Owned dental list", "source": "RDS customer research", "filename": "dental.csv",
              "rights_statement": "I independently own these records and may store and export them.",
              "storage_permitted": "true", "export_permitted": "true"}
    assert client.post("/api/bulk/datasets", params={**params, "source": "Google Maps"},
                       content=output.getvalue().encode()).status_code == 422
    imported = client.post("/api/bulk/datasets", params=params, content=output.getvalue().encode())
    assert imported.status_code == 201, imported.text
    dataset = imported.json()
    assert dataset["records_count"] == 2 and dataset["duplicates_skipped"] == 1
    filters = {"country": "India", "state": "Maharashtra", "categories": ["Dental clinic"]}
    body = {"name": "Maharashtra dental", "dataset_id": dataset["id"], "target_count": 500,
            "max_api_budget": 0, "filters": filters, "approve_estimate": True}
    estimate = client.post("/api/bulk/campaigns/estimate", json=body).json()
    assert estimate["matching_records"] == 2 and estimate["estimated_api_cost"] == 0
    started = client.post("/api/bulk/campaigns", json=body)
    assert started.status_code == 201, started.text
    campaign_id = started.json()["id"]
    assert queued == [campaign_id]
    assert bulk.process_batch(campaign_id) is False
    assert client.get(f"/api/bulk/campaigns/{campaign_id}").json()["status"] == "completed"
    listed = client.get(f"/api/bulk/campaigns/{campaign_id}/results?limit=1").json()
    assert listed["total"] == 2 and len(listed["items"]) == 1
    assert client.get(f"/api/bulk/campaigns/{campaign_id}/results?limit=1&offset=1").json()["total"] == 2
    payload = {"scope": "bulk_filtered", "campaign_id": campaign_id, "format": "csv"}
    preview = client.post("/api/export/preview", json=payload).json()
    assert preview["total"] == 2 and preview["with_exportable_contact"] == 2
    csv_response = client.post("/api/export", json=payload)
    assert csv_response.status_code == 200
    records = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert len(records) == 2
    first = next(row for row in records if row["Business Name"] == "Example Dental Clinic")
    assert first["Contact Number"] == "'+91 9876543210"  # CSV formula-safe; XLSX keeps the exact text.
    assert first["City"] == "Nagpur" and first["State / Region"] == "Maharashtra"
    assert first["Website URL"] == "https://example.com" and first["Website Status"] == "Website Listed"
    assert first["Rating"] == "4.8" and first["Reviews Count"] == "250"
    assert first["Business Status"] == "operational" and first["Data Source"] == "RDS customer research"
    xlsx_response = client.post("/api/export", json={**payload, "format": "xlsx"})
    assert xlsx_response.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx_response.content)).active
    assert sheet.max_row == 3 and sheet.freeze_panes == "E2" and sheet.auto_filter.ref
    columns = {cell.value: cell.column for cell in sheet[1]}
    excel_first = next(row for row in list(sheet.iter_rows(min_row=2)) if row[columns["Business Name"] - 1].value == "Example Dental Clinic")
    assert excel_first[columns["Contact Number"] - 1].value == "+91 9876543210"
    assert excel_first[columns["Rating"] - 1].value == 4.8
    assert excel_first[columns["Reviews Count"] - 1].value == 250
    saved = client.post(f"/api/bulk/campaigns/{campaign_id}/save", json={"ids": [listed["items"][0]["id"]]})
    assert saved.status_code == 200 and saved.json()["created"] == 1
    assert client.get(f"/api/bulk/campaigns/{campaign_id}/results").json()["items"][0]["crm_status"] == "Saved"
    assert client.post("/api/export", json={"scope": "selected", "place_ids": ["OWN-1"], "format": "csv"}).status_code == 200


def test_bulk_import_filters_checkpoint_pause_resume_and_queue_failure(logged_in, monkeypatch):
    client = logged_in
    rows = [
        ["Business Name", "Country", "State", "City", "Business Category", "Website Status", "Rating", "Reviews Count", "Business Status"],
        ["A Clinic", "India", "Maharashtra", "Nagpur", "Dental", "Listed", "4.8", "250", "Operational"],
        ["B Clinic", "India", "Maharashtra", "Pune", "Dental", "Not Listed", "4.0", "10", "Temporarily Closed"],
        ["C Clinic", "India", "Maharashtra", "Pune", "Dental", "Unknown", "3.0", "5", "Permanently Closed"],
    ]
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    params = {"name": "Filter fixture", "source": "RDS verified fieldwork", "filename": "fixture.csv",
              "rights_statement": "RDS owns and can store and export this independent data.",
              "storage_permitted": "true", "export_permitted": "true"}
    dataset = client.post("/api/bulk/datasets", params=params, content=out.getvalue().encode()).json()
    base = {"name": "Filter job", "dataset_id": dataset["id"], "target_count": 100,
            "max_api_budget": 0, "filters": {"country": "India", "state": "Maharashtra"}, "approve_estimate": True}
    def count(**filter_fields):
        return client.post("/api/bulk/campaigns/estimate", json={**base, "filters": {**base["filters"], **filter_fields}}).json()["matching_records"]
    assert count() == 1  # permanent and temporary closures excluded by default
    assert count(business_status="include_temporary") == 2
    assert count(business_status="all") == 2
    assert count(cities=["Nagpur"]) == 1
    assert count(cities=["Nagpur", "Pune"], business_status="include_temporary") == 2
    assert count(website_status="not_listed", business_status="include_temporary") == 1
    assert count(min_rating=4.5) == 1 and count(max_reviews=20, business_status="include_temporary") == 1
    assert client.post("/api/bulk/campaigns/estimate", json={**base, "max_api_budget": 1}).status_code == 422

    async def fail_enqueue(_):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(bulk, "_enqueue", fail_enqueue)
    failed = client.post("/api/bulk/campaigns", json=base)
    assert failed.status_code == 503
    failed_id = client.get("/api/bulk/campaigns").json()[0]["id"]
    assert client.get(f"/api/bulk/campaigns/{failed_id}").json()["status"] == "failed"
    queued = []

    async def enqueue(campaign_id):
        queued.append(campaign_id)

    monkeypatch.setattr(bulk, "_enqueue", enqueue)
    assert client.post(f"/api/bulk/campaigns/{failed_id}/action", json={"action": "retry"}).status_code == 200
    assert client.post(f"/api/bulk/campaigns/{failed_id}/action", json={"action": "pause"}).json()["status"] == "paused"
    assert bulk.process_batch(failed_id) is False
    assert client.get(f"/api/bulk/campaigns/{failed_id}").json()["examined"] == 0
    assert client.post(f"/api/bulk/campaigns/{failed_id}/action", json={"action": "resume"}).json()["status"] == "queued"
    assert queued == [failed_id, failed_id]
    assert bulk.process_batch(failed_id) is False
    assert client.get(f"/api/bulk/campaigns/{failed_id}").json()["qualified"] == 1
    assert client.post(f"/api/bulk/campaigns/{failed_id}/action", json={"action": "cancel"}).status_code == 409


def test_bulk_5000_import_checkpoint_pagination_and_exports(logged_in, monkeypatch):
    client = logged_in
    async def enqueue(_):
        return None
    monkeypatch.setattr(bulk, "_enqueue", enqueue)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Business Name", "Contact Number", "Website URL", "City", "State", "Country", "Full Address", "Business Status"])
    for index in range(5000):
        writer.writerow([f"Fixture Business {index:04d}", f"+91 90000{index:05d}", f"https://example{index}.com",
                         "Nagpur" if index % 2 else "Pune", "Maharashtra", "India", f"{index} Test Road", "Operational"])
    params = {"name": "Five thousand owned rows", "source": "RDS authorized test fixture", "filename": "five_thousand.csv",
              "rights_statement": "RDS owns and may store and export every fixture business record.",
              "storage_permitted": "true", "export_permitted": "true"}
    dataset_response = client.post("/api/bulk/datasets", params=params, content=out.getvalue().encode())
    assert dataset_response.status_code == 201, dataset_response.text
    dataset = dataset_response.json()
    assert dataset["records_count"] == 5000
    body = {"name": "Five thousand", "dataset_id": dataset["id"], "target_count": 5000,
            "max_api_budget": 0, "filters": {"country": "India"}, "approve_estimate": True}
    campaign = client.post("/api/bulk/campaigns", json=body).json()
    campaign_id = campaign["id"]
    assert bulk.process_batch(campaign_id) is True
    assert client.get(f"/api/bulk/campaigns/{campaign_id}").json()["examined"] == 250
    for _ in range(19):
        bulk.process_batch(campaign_id)
    done = client.get(f"/api/bulk/campaigns/{campaign_id}").json()
    assert done["status"] == "completed" and done["qualified"] == 5000 and done["examined"] == 5000
    assert client.get(f"/api/bulk/campaigns/{campaign_id}/results?offset=4975&limit=25").json()["total"] == 5000
    payload = {"format": "csv", "scope": "bulk_filtered", "campaign_id": campaign_id}
    csv_response = client.post("/api/export", json=payload)
    assert csv_response.status_code == 200 and csv_response.headers["x-export-count"] == "5000"
    exported = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert len(exported) == 5000 and all(row["Business Name"] and row["Contact Number"] for row in exported)
    xlsx_response = client.post("/api/export", json={**payload, "format": "xlsx"})
    assert xlsx_response.status_code == 200 and xlsx_response.headers["x-export-count"] == "5000"
    sheet = load_workbook(io.BytesIO(xlsx_response.content), read_only=True).active
    assert sheet.max_row == 5001
    first_ids = [item["id"] for item in client.get(f"/api/bulk/campaigns/{campaign_id}/results?limit=100").json()["items"]]
    saved = client.post(f"/api/bulk/campaigns/{campaign_id}/save", json={"ids": first_ids})
    assert saved.status_code == 200 and saved.json()["created"] == 100
    again = client.post(f"/api/bulk/campaigns/{campaign_id}/save", json={"ids": first_ids})
    assert again.status_code == 200 and again.json()["existing"] == 100


def test_overture_no_upload_campaign_checkpoint_export_and_crm(logged_in, monkeypatch):
    """Exercise the whole no-upload path without relying on a remote release in CI."""
    from shapely.geometry import box

    queued = []

    async def enqueue(campaign_id):
        queued.append(campaign_id)

    def boundary(iso3, level, name="", within=None):
        assert iso3 == "IND"
        assert (level, name) in {("ADM1", "Maharashtra"), ("ADM0", "")}
        return box(72, 15, 75, 18), {"shapeName": name or "India"}, {
            "boundarySource": "geoBoundaries test", "boundaryLicense": "CC BY"}

    def scan(release, tile, geometry, filters, remaining):
        assert release == "2026-11-18.0" and geometry.covers(box(73, 16, 73.1, 16.1))
        assert remaining == 100 and filters["category"] == "Dental Clinics"
        return [{"external_id": "ov-real-shaped-1", "name": "Example Dental Studio", "phone": "+919876543210",
                 "email": "office@example.org", "website": "https://example.org", "website_status": "listed",
                 "category": "dental_clinic", "city": "Pune", "state": "Maharashtra", "country": "India",
                 "district": "", "address": "12 Main Road, Pune", "operating_status": "operational",
                 "source_metadata": json.dumps({"release": release, "sources": [{"dataset": "fixture"}]})}], 4

    monkeypatch.setattr(bulk, "_enqueue", enqueue)
    monkeypatch.setattr(overture, "_enqueue", enqueue)
    monkeypatch.setattr(overture, "_boundary", boundary)
    monkeypatch.setattr(overture, "_release", lambda: "2026-11-18.0")
    monkeypatch.setattr(overture, "_scan", scan)
    assert logged_in.get("/api/bulk/datasets").json() == []
    body = {"name": "No-upload state search", "country": "India", "state": "Maharashtra",
            "scope": "state", "category": "Dental Clinics", "target_count": 100,
            "max_tiles": 1, "approve_estimate": True}
    estimate = logged_in.post("/api/bulk/overture/estimate", json=body)
    assert estimate.status_code == 200 and estimate.json()["tiles_budgeted"] == 1
    started = logged_in.post("/api/bulk/overture/campaigns", json=body)
    assert started.status_code == 201, started.text
    campaign_id = started.json()["id"]
    assert queued == [campaign_id]
    assert overture.process_batch(campaign_id) is False
    assert overture.process_batch(campaign_id) is False  # duplicate queue delivery
    campaign = logged_in.get(f"/api/bulk/campaigns/{campaign_id}").json()
    assert campaign["status"] == "completed" and campaign["qualified"] == 1 and campaign["tile_cursor"] == 1
    listed = logged_in.get(f"/api/bulk/campaigns/{campaign_id}/results").json()
    assert listed["total"] == 1 and listed["items"][0]["phone"] == "+919876543210"
    assert listed["items"][0]["crm_status"] == "Not Saved"
    payload = {"format": "csv", "scope": "bulk_filtered", "campaign_id": campaign_id}
    csv_response = logged_in.post("/api/export", json=payload)
    assert csv_response.status_code == 200
    record = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))[0]
    assert record["Business Name"] == "Example Dental Studio" and record["City"] == "Pune"
    assert record["Contact Number"] == "'+919876543210" and record["Website URL"] == "https://example.org"
    assert record["Rating"] == "" and record["Reviews Count"] == ""
    xlsx_response = logged_in.post("/api/export", json={**payload, "format": "xlsx"})
    assert xlsx_response.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx_response.content), read_only=True).active
    columns = {cell.value: cell.column for cell in sheet[1]}
    assert sheet.max_row == 2 and sheet.cell(2, columns["Business Name"]).value == "Example Dental Studio"
    assert sheet.cell(2, columns["Contact Number"]).value == "+919876543210"
    business_id = listed["items"][0]["id"]
    saved = logged_in.post(f"/api/bulk/campaigns/{campaign_id}/save", json={"ids": [business_id]})
    assert saved.status_code == 200 and saved.json()["created"] == 1
    company_id = saved.json()["items"][0]["company_id"]
    profile = logged_in.get(f"/api/crm/companies/{company_id}")
    assert profile.status_code == 200
    assert profile.json()["name"] == "Example Dental Studio"
    assert profile.json()["phone"] == "+919876543210"
    assert logged_in.get(f"/api/bulk/campaigns/{campaign_id}/results").json()["items"][0]["crm_status"] == "Saved"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ImportedBusiness)) == 1
        assert db.scalar(select(Company).where(Company.id == company_id)).source_metadata


def test_autopilot_scheduled_overture_qualification_import_and_drafts(logged_in, monkeypatch):
    """Cloud worker stages run without Google scraping or sending messages."""
    from shapely.geometry import box

    queued = []

    async def enqueue(campaign_id):
        queued.append(campaign_id)

    def boundary(iso3, level, name="", within=None):
        assert iso3 == "IND" and level == "ADM1" and name == "Maharashtra"
        return box(72, 15, 75, 18), {}, {"boundarySource": "geoBoundaries test", "boundaryLicense": "CC BY"}

    def scan(release, tile, geometry, filters, remaining):
        assert release == "2026-11-18.0" and remaining == 100
        return [{"external_id": "autopilot-dental-1", "name": "Real Dental Example", "phone": "+919876543210",
                 "email": "info@dental.example", "website": "", "website_status": "not_listed",
                 "category": "dental_clinic", "city": "Pune", "state": "Maharashtra", "country": "India",
                 "district": "", "address": "12 Main Road", "operating_status": "unknown",
                 "source_metadata": json.dumps({"release": release, "sources": [{"dataset": "fixture"}]})}], 1

    monkeypatch.setattr(overture, "_enqueue", enqueue)
    monkeypatch.setattr(overture, "_boundary", boundary)
    monkeypatch.setattr(overture, "_release", lambda: "2026-11-18.0")
    monkeypatch.setattr(autopilot, "_release", lambda: "2026-11-18.0")
    monkeypatch.setattr(overture, "_scan", scan)
    payload = {"name": "Dental outreach", "targets": [{"country": "India", "state": "Maharashtra", "scope": "state",
               "category": "Dental Clinic", "target_count": 100, "max_tiles": 1}], "frequency": "daily",
               "service_name": "Dental Website Development", "auto_import": "high", "daily_import_cap": 2,
               "approved_budget": True}
    created = logged_in.post("/api/crm/autopilot/campaigns", json=payload)
    assert created.status_code == 201, created.text
    assert created.json()["enabled"] is False
    campaign_id = created.json()["id"]
    assert logged_in.patch(f"/api/crm/autopilot/campaigns/{campaign_id}/state", json={"enabled": True}).status_code == 200
    started = logged_in.post(f"/api/crm/autopilot/campaigns/{campaign_id}/run")
    assert started.status_code == 200, started.text
    bulk_id = started.json()["bulk_campaign_id"]
    assert queued == [bulk_id]
    assert overture.process_batch(bulk_id) is False
    assert autopilot.qualify_batch(bulk_id) is False
    queue = logged_in.get("/api/crm/autopilot/qualified").json()
    assert queue["total"] == 1
    lead = queue["items"][0]
    assert lead["score"] >= 80 and lead["priority"] == "High Priority"
    assert lead["company_id"] and lead["auto_imported"] is True
    assert "Real Dental Example" in lead["email_subject"] and "Real Dental Example" in lead["email_body"]
    assert sum(reason["points"] for reason in lead["reasons"]) == lead["score"]
    assert logged_in.get("/api/crm/autopilot/runs").json()[0]["status"] == "completed"
    assert logged_in.get("/api/crm/autopilot/dashboard").json()["proposals_prepared"] == 1
    assert logged_in.post(f"/api/crm/autopilot/qualified/{lead['id']}/send-email").status_code == 422  # no consent
    again = logged_in.post(f"/api/crm/autopilot/campaigns/{campaign_id}/run")
    assert again.status_code == 200
    assert len(queued) == 2
    assert overture.process_batch(again.json()["bulk_campaign_id"]) is False
    assert autopilot.qualify_batch(again.json()["bulk_campaign_id"]) is False
    assert logged_in.get("/api/crm/autopilot/qualified").json()["total"] == 1  # stable identity


def test_overture_scope_normalization_and_country_tile_budget(logged_in, monkeypatch):
    from shapely.geometry import box

    async def enqueue(_):
        return None

    def boundary(iso3, level, name="", within=None):
        assert iso3 == "IND" and level == "ADM0" and not name
        return box(70, 15, 80, 25), {}, {"boundarySource": "geoBoundaries", "boundaryLicense": "CC BY"}

    monkeypatch.setattr(overture, "_enqueue", enqueue)
    monkeypatch.setattr(overture, "_boundary", boundary)
    monkeypatch.setattr(overture, "_release", lambda: "2026-11-18.0")
    body = {"name": "Country budget", "country": "India", "state": "Maharashtra", "scope": "country",
            "category": "Dental Clinics", "target_count": 10, "max_tiles": 1, "approve_estimate": True}
    estimate = logged_in.post("/api/bulk/overture/estimate", json=body).json()
    assert estimate["tiles_total"] == 4 and estimate["tiles_budgeted"] == 1
    created = logged_in.post("/api/bulk/overture/campaigns", json=body)
    assert created.status_code == 201, created.text
    campaign = created.json()
    assert campaign["filters"]["state"] == "" and campaign["max_tiles"] == 1


def test_overture_dental_taxonomy_excludes_student_union():
    import re

    pattern = re.compile(overture._category_pattern("Dental Clinics"), re.IGNORECASE)
    assert all(pattern.search(value) for value in ("dental_clinic", "general_dentistry", "pediatric_dentistry"))
    assert not pattern.search("student_union") and not pattern.search("dental_supply_store")
    assert overture._region_name("IN-MP", "IN") == "Madhya Pradesh"
    assert overture._region_name("MP", "IN") == "Madhya Pradesh"


@pytest.mark.skipif(os.getenv("OVERTURE_LIVE") != "1", reason="opt-in live Overture provider acceptance test")
def test_overture_live_maharashtra_100_no_upload_export_crm(logged_in, monkeypatch):
    """Run with OVERTURE_LIVE=1 after an Overture release, including real Parquet access."""
    async def enqueue(_):
        return None

    monkeypatch.setattr(overture, "_enqueue", enqueue)
    assert logged_in.get("/api/bulk/datasets").json() == []
    body = {"name": "Live Maharashtra dental acceptance", "country": "India", "state": "Maharashtra",
            "scope": "state", "category": "Dental Clinics", "target_count": 100,
            "max_tiles": 20, "approve_estimate": True}
    created = logged_in.post("/api/bulk/overture/campaigns", json=body)
    assert created.status_code == 201, created.text
    campaign_id = created.json()["id"]
    for _ in range(20):
        if not overture.process_batch(campaign_id):
            break
    campaign = logged_in.get(f"/api/bulk/campaigns/{campaign_id}").json()
    assert campaign["status"] == "completed" and campaign["qualified"] > 0
    rows = logged_in.get(f"/api/bulk/campaigns/{campaign_id}/results?limit=100").json()["items"]
    assert rows and any(row["name"] and row["phone"] and row["city"] for row in rows)
    import re
    assert all(re.search(overture._category_pattern("Dental Clinics"), row["category"], re.IGNORECASE) for row in rows)
    payload = {"scope": "bulk_filtered", "format": "csv", "campaign_id": campaign_id}
    csv_response = logged_in.post("/api/export", json=payload)
    xlsx_response = logged_in.post("/api/export", json={**payload, "format": "xlsx"})
    assert csv_response.status_code == xlsx_response.status_code == 200
    csv_rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert len(csv_rows) == campaign["qualified"]
    sheet = load_workbook(io.BytesIO(xlsx_response.content), read_only=True).active
    assert sheet.max_row == len(csv_rows) + 1
    saved = logged_in.post(f"/api/bulk/campaigns/{campaign_id}/save", json={"ids": [rows[0]["id"]]})
    assert saved.status_code == 200 and saved.json()["created"] == 1
    assert logged_in.get(f"/api/crm/companies/{saved.json()['items'][0]['company_id']}").json()["name"]


def test_contact_workspace_manual_history_filters_and_conversion(logged_in):
    with SessionLocal() as db:
        company = Company(name="KK Salons", category="Salon", city="Bengaluru", phone="+911234567890",
                          contact_data_source="Owner-provided directory", profile_data_source="Owner-provided directory",
                          assigned_to="admin", source="manual")
        db.add(company)
        db.flush()
        person = Contact(company_id=company.id, first_name="Kiran", last_name="K", phone="+919999888877",
                         assigned_to="admin")
        db.add(person)
        db.commit()
        company_id, contact_id = company.id, person.id
    page = logged_in.get("/api/crm/workspace?limit=5")
    assert page.status_code == 200, page.text
    row = page.json()["items"][0]
    assert row["name"] == "KK Salons" and row["contact_name"] == "Kiran K"
    assert row["phone_display"] == "+919999888877" and not row["proposal_sent"] and not row["called"]
    proposal = {"company_id": company_id, "contact_id": contact_id, "action": "whatsapp_proposal",
                "channel": "WhatsApp", "summary": "Sent approved proposal outside CRM",
                "message_text": "Website proposal", "idempotency_key": "proposal-test-request-001"}
    sent = logged_in.post("/api/crm/engagements", json=proposal)
    assert sent.status_code == 201, sent.text
    assert logged_in.post("/api/crm/engagements", json=proposal).json()["id"] == sent.json()["id"]
    after = logged_in.get("/api/crm/workspace?proposal_sent=true").json()
    assert after["total"] == 1 and after["items"][0]["proposal_source"] == "manual"
    rejected = logged_in.post("/api/crm/engagements", json={**proposal, "status": "withdrawn",
        "idempotency_key": "proposal-test-request-002"})
    assert rejected.status_code == 422
    corrected = logged_in.post("/api/crm/engagements", json={**proposal, "status": "withdrawn",
        "reason": "Marked the wrong business", "idempotency_key": "proposal-test-request-003"})
    assert corrected.status_code == 201 and not logged_in.get("/api/crm/workspace").json()["items"][0]["proposal_sent"]
    history = logged_in.get(f"/api/crm/engagements?company_id={company_id}").json()
    assert [item["status"] for item in history] == ["withdrawn", "confirmed"]
    call = logged_in.post("/api/crm/engagements", json={"company_id": company_id, "contact_id": contact_id,
        "action": "phone_call", "channel": "Phone Call", "outcome": "Interested", "notes": "Asked for a quote",
        "follow_up_at": "2030-01-02T09:00:00Z", "idempotency_key": "call-test-request-0001"})
    assert call.status_code == 201, call.text
    assert logged_in.get("/api/crm/workspace?called=true").json()["total"] == 1
    assert logged_in.get("/api/crm/workspace").json()["items"][0]["next_follow_up_at"]
    conversation = logged_in.post("/api/crm/engagements", json={"company_id": company_id, "contact_id": contact_id,
        "action": "conversation", "channel": "Phone Call", "summary": "Discussed website scope",
        "idempotency_key": "conversation-test-001"})
    assert conversation.status_code == 201
    assert logged_in.patch(f"/api/crm/workspace/{company_id}/status", json={"sales_status": "Interested"}).status_code == 200
    assert logged_in.patch(f"/api/crm/workspace/{company_id}/status", json={"sales_status": "Project Finalized"}).status_code == 422
    stages = logged_in.get("/api/crm/stages").json()
    won = next(stage for stage in stages if stage["kind"] == "won")
    body = {"contact_id": contact_id, "stage_id": won["id"], "title": "KK Salons website",
            "service": "Website development", "project_scope": "Five pages and booking",
            "estimated_value": 90000, "agreed_value": 85000, "currency": "INR"}
    assert logged_in.post(f"/api/crm/workspace/{company_id}/convert", json=body).status_code == 422
    created = logged_in.post(f"/api/crm/workspace/{company_id}/convert",
                             json={**body, "finalization_confirmed": True})
    assert created.status_code == 200, created.text
    deal = created.json()
    assert deal["company_id"] == company_id and deal["contact_id"] == contact_id and deal["agreed_value"] == 85000
    assert logged_in.get("/api/crm/workspace?finalized=true&deal_created=true").json()["total"] == 1
    assert len(logged_in.get("/api/crm/deals").json()) == 1
    assert logged_in.get("/api/crm/workspace").json()["total"] == 1
    assert logged_in.post(f"/api/crm/workspace/{company_id}/convert",
                          json={**body, "finalization_confirmed": True}).status_code == 409
    updated = logged_in.post(f"/api/crm/workspace/{company_id}/convert",
                            json={**body, "existing_deal_id": deal["id"], "finalization_confirmed": True,
                                  "agreed_value": 80000})
    assert updated.status_code == 200 and updated.json()["id"] == deal["id"]
    assert len(logged_in.get("/api/crm/deals").json()) == 1
    another = logged_in.post(f"/api/crm/workspace/{company_id}/convert",
        json={**body, "stage_id": next(stage["id"] for stage in stages if stage["name"] == "Interested"),
              "title": "KK Salons SEO", "create_another": True})
    assert another.status_code == 200 and another.json()["id"] != deal["id"]
    assert len(logged_in.get("/api/crm/deals").json()) == 2
    assert any(a["action"] == "deal.updated_from_contacts" for a in logged_in.get(f"/api/crm/activities?company_id={company_id}").json())


def test_contact_workspace_provider_proposal_and_bulk_actions(logged_in):
    with SessionLocal() as db:
        rows = [Company(name=f"Prospect {n}", assigned_to="admin", source="manual") for n in range(3)]
        db.add_all(rows)
        db.flush()
        ids = [row.id for row in rows]
        db.add(WhatsAppMessage(provider_message_id="wamid.proposal-test", company_id=ids[0],
            phone="+911111111111", direction="outbound", message_type="template",
            template_name="website_proposal", purpose="proposal", status="submitted"))
        db.commit()
    first = logged_in.get("/api/crm/workspace?proposal_sent=true&limit=2").json()
    assert first["total"] == 1 and first["items"][0]["proposal_source"] == "provider"
    assert first["items"][0]["provider_message_id"] == "wamid.proposal-test"
    bulk = logged_in.post("/api/crm/workspace/bulk", json={"company_ids": ids, "action": "status", "value": "Follow-up Required"})
    assert bulk.status_code == 200 and bulk.json()["updated"] == 3
    assert logged_in.get("/api/crm/workspace?sales_status=Follow-up%20Required&limit=2").json()["total"] == 3
    assert logged_in.post("/api/crm/workspace/bulk", json={"company_ids": ids[:2], "action": "tags", "value": "priority, salon"}).status_code == 200
    assert logged_in.post("/api/crm/workspace/bulk", json={"company_ids": ids[:1], "action": "archive"}).status_code == 200
    assert logged_in.get("/api/crm/workspace").json()["total"] == 2
    assert logged_in.get("/api/crm/workspace?include_archived=true").json()["total"] == 3


def test_contact_workspace_pagination_and_partial_live_details(logged_in):
    with SessionLocal() as db:
        rows = [Company(name=f"Page Business {n:02d}", assigned_to="admin", source="manual") for n in range(30)]
        linked = [Company(place_id=place_id, assigned_to="admin", source="google_maps") for place_id in ("A1", "ERR", "obsolete")]
        db.add_all(rows + linked)
        db.commit()
        linked_ids = [row.id for row in linked]
    first = logged_in.get("/api/crm/workspace?limit=25&sort=name_asc")
    second = logged_in.get("/api/crm/workspace?limit=25&offset=25&sort=name_asc")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["total"] == second.json()["total"] == 33
    assert len(first.json()["items"]) == 25 and len(second.json()["items"]) == 8
    assert not ({row["id"] for row in first.json()["items"]} & {row["id"] for row in second.json()["items"]})
    assert {row["id"] for row in first.json()["items"] + second.json()["items"]} == {row.id for row in rows + linked}
    result = logged_in.post("/api/crm/workspace/live", json={"company_ids": linked_ids})
    assert result.status_code == 200, result.text
    by_id = {item["id"]: item for item in result.json()["items"]}
    assert by_id[linked_ids[0]]["place"]["name"] and not by_id[linked_ids[0]]["error"]
    assert by_id[linked_ids[1]]["error_status"] == 502
    assert by_id[linked_ids[2]]["place"] is None and not by_id[linked_ids[2]]["error"]
    partial = logged_in.post("/api/crm/workspace/live", json={"company_ids": [linked_ids[0], 999999]})
    assert partial.status_code == 200
    assert [item["id"] for item in partial.json()["items"]] == [linked_ids[0]]
    assert logged_in.post("/api/crm/workspace/live", json={"company_ids": list(range(11))}).status_code == 422


def test_existing_25_unnamed_companies_resolve_all_visible_batches_without_persistence(logged_in):
    with SessionLocal() as db:
        rows = [Company(place_id=f"COMPANY25-{number}", name="", assigned_to="admin",
                        source="Google Maps Place ID", crm_saved=True) for number in range(1, 26)]
        db.add_all(rows)
        db.add(Company(name="Manually Named Company", profile_data_source="RDS intake form",
                       assigned_to="admin", source="manual", crm_saved=True))
        db.commit()
        expected = {row.id: (row.place_id, f"Live Company {int(row.place_id.rsplit('-', 1)[-1]):02d}")
                    for row in rows}
        original_count = db.scalar(select(func.count()).select_from(Company))
    page = logged_in.get("/api/crm/workspace?limit=25&sort=oldest").json()
    assert page["total"] == 26 and len(page["items"]) == 25
    assert all(row["name"] == "" and row["id"] in expected for row in page["items"])
    observed = {}
    sizes = []
    for start in range(0, 25, 10):
        group = page["items"][start:start + 10]
        sizes.append(len(group))
        response = logged_in.post("/api/crm/workspace/live", json={"company_ids": [row["id"] for row in group]})
        assert response.status_code == 200, response.text
        for item in response.json()["items"]:
            observed[item["id"]] = (item["requested_place_id"], item["place"]["name"])
    assert sizes == [10, 10, 5]
    assert observed == expected
    assert len(urls) == 25
    reopened = logged_in.get("/api/crm/workspace?limit=25&sort=oldest").json()
    assert [row["id"] for row in reopened["items"]] == [row["id"] for row in page["items"]]
    manual = logged_in.get("/api/crm/workspace?limit=25&offset=25&sort=oldest").json()["items"][0]
    assert manual["authorized_details"]["name"] == "Manually Named Company"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Company)) == original_count
        assert all(db.get(Company, company_id).name == "" for company_id in expected)
