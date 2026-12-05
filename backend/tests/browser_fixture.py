"""Local full-stack browser fixture: real API/DB and deterministic Google transport.

Run only against a disposable SQLite database after ``alembic upgrade head``.
This module is never imported by the production application.
"""
from urllib.parse import unquote

import httpx
from sqlalchemy import func, select

from app.db import SessionLocal
from app.main import app, places
from app.models import Lead
from app.places import PlacesClient


with SessionLocal() as db:
    if not db.scalar(select(func.count(Lead.id))):
        db.add_all([Lead(place_id="browser-transient", notes="error-fixture"),
                    Lead(place_id="browser-unavailable", notes="error-fixture")])
        db.add_all(Lead(place_id=f"browser-five-{number}", notes="five-fixture") for number in range(1, 6))
        db.add_all(Lead(place_id=f"browser-ten-{number}", notes="ten-fixture") for number in range(1, 11))
        db.add_all(Lead(place_id=f"browser-place-{number}", notes="") for number in range(1, 101))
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
