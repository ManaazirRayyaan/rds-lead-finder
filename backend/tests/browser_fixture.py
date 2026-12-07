"""Local full-stack browser fixture: real API/DB and deterministic Google transport.

Run only against a disposable SQLite database after ``alembic upgrade head``.
This module is never imported by the production application.
"""
from contextlib import asynccontextmanager
from urllib.parse import unquote

import httpx
from sqlalchemy import func, select

from app.db import SessionLocal
from app.main import app, places
from app.models import Company, ImportDataset, ImportedBusiness, Lead
from app.places import PlacesClient


with SessionLocal() as db:
    if not db.scalar(select(func.count(Lead.id))):
        db.add_all([Lead(place_id="browser-transient", notes="error-fixture"),
                    Lead(place_id="browser-unavailable", notes="error-fixture")])
        db.add_all(Lead(place_id=f"browser-five-{number}", notes="five-fixture") for number in range(1, 6))
        db.add_all(Lead(place_id=f"browser-ten-{number}", notes="ten-fixture") for number in range(1, 11))
        db.add_all(Lead(place_id=f"browser-place-{number}", notes="") for number in range(1, 101))
        db.commit()
    if not db.scalar(select(func.count(Company.id))):
        leads = list(db.scalars(select(Lead).where(Lead.place_id.like("browser-place-%"))))
        for lead in leads:
            company = Company(place_id=lead.place_id, name="", source="Google Maps Place ID",
                              assigned_to="admin", crm_saved=True)
            db.add(company)
            db.flush()
            lead.company_id = company.id
        db.commit()
    if not db.scalar(select(func.count(ImportDataset.id))):
        company = db.scalar(select(Company).where(Company.place_id == "browser-place-1"))
        dataset = ImportDataset(provider="authorized_import", name="Browser fixture",
                                source_label="RDS-owned browser fixture", imported_by="admin",
                                rights_statement="Disposable test data with storage and export rights",
                                storage_permitted=True, export_permitted=True, outreach_permitted=False)
        db.add(dataset)
        db.flush()
        db.add(ImportedBusiness(dataset_id=dataset.id, source_row=2, identity_key="fixture:1",
                                company_id=company.id, name="Authorized Browser Business 1",
                                phone="+91 80000 00001", website="https://authorized.example",
                                address="1 Owned Street", city="Bengaluru", state="Karnataka",
                                country="India", rating=4.8, reviews_count=58))
        db.commit()


attempts = {}


def google(request: httpx.Request) -> httpx.Response:
    place_id = unquote(request.url.path.rsplit("/", 1)[-1])
    attempts[place_id] = attempts.get(place_id, 0) + 1
    if place_id == "browser-unavailable":
        return httpx.Response(404, json={"error": {"message": "Not found"}})
    if place_id == "browser-transient" and attempts[place_id] == 1:
        return httpx.Response(500, json={"error": {"message": "Temporary fixture failure"}})
    number = place_id.rsplit("-", 1)[-1]
    return httpx.Response(200, json={
        "id": place_id, "displayName": {"text": f"Browser Business {number}"},
        "formattedAddress": f"{number} Test Street, Bengaluru, India",
        "nationalPhoneNumber": "+91 80000 00000", "internationalPhoneNumber": "+918000000000",
        "websiteUri": f"https://business-{number}.example", "rating": 4.5,
        "userRatingCount": 42, "businessStatus": "OPERATIONAL",
        "googleMapsUri": f"https://www.google.com/maps/search/?api=1&query=Google&query_place_id={place_id}",
    })


fixture_client = PlacesClient("browser-fixture-key", transport=httpx.MockTransport(google))
app.dependency_overrides[places] = lambda: fixture_client


@asynccontextmanager
async def fixture_lifespan(application):
    application.state.places = fixture_client
    try:
        yield
    finally:
        await fixture_client.aclose()


app.router.lifespan_context = fixture_lifespan
