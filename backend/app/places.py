"""Thin client for Google Places API (New).

Only the fields shown in the lead table are requested. Phone, website, rating,
and rating count use the Places Enterprise field tier. Business status is Pro.
"""
from __future__ import annotations

import asyncio
import math
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx

BASE = "https://places.googleapis.com/v1"

# Text Search (New) response fields. Phone and website put the request in the
# Enterprise tier; that is the price of getting them in a single call.
SEARCH_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.websiteUri",
        "places.rating",
        "places.userRatingCount",
        "places.businessStatus",
        "places.googleMapsUri",
        "nextPageToken",
    ]
)
DETAILS_MASK = ",".join(
    [
        "id",
        "displayName",
        "formattedAddress",
        "addressComponents",
        "primaryTypeDisplayName",
        "nationalPhoneNumber",
        "internationalPhoneNumber",
        "websiteUri",
        "rating",
        "userRatingCount",
        "businessStatus",
        "googleMapsUri",
    ]
)
CENTER_MASK = "places.location"
PAGE_SIZE = 20
KNOWN_STATUSES = {"OPERATIONAL", "CLOSED_TEMPORARILY", "CLOSED_PERMANENTLY", "FUTURE_OPENING"}


class PlacesError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


def maps_link(place_id: str) -> str:
    """Documented Google Maps URL for a Place ID."""
    query = urlencode({"api": "1", "query": "Google", "query_place_id": place_id})
    return f"https://www.google.com/maps/search/?{query}"


def _website(place: dict[str, Any], *, requested: bool) -> tuple[str, str]:
    """Distinguish a requested-but-omitted website from an unverified value."""
    if not requested:
        return "", "unknown"
    if "websiteUri" not in place:
        return "", "no_website_reported"
    value = place["websiteUri"]
    if not isinstance(value, str):
        return "", "unknown"
    try:
        parts = urlsplit(value.strip())
        if parts.scheme in {"http", "https"} and parts.hostname:
            return value.strip(), "has_website"
    except ValueError:
        pass
    return "", "unknown"


def normalize(place: dict[str, Any], *, website_requested: bool = False) -> dict[str, Any]:
    pid = place.get("id", "")
    intl = (place.get("internationalPhoneNumber") or "").replace(" ", "")
    display_name = place.get("displayName")
    if not isinstance(display_name, dict):
        display_name = {}
    rating = place.get("rating")
    review_count = place.get("userRatingCount")
    website, website_availability = _website(place, requested=website_requested)
    status = place.get("businessStatus")
    components = place.get("addressComponents")
    if not isinstance(components, list):
        components = []
    def address_part(*types: str) -> str:
        for component in components:
            if isinstance(component, dict) and any(kind in component.get("types", []) for kind in types):
                return component.get("longText") or ""
        return ""
    primary_type = place.get("primaryTypeDisplayName")
    return {
        "place_id": pid,
        "name": display_name.get("text", ""),
        "phone": place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber") or "",
        "phone_tel": intl,
        "website": website,
        "website_availability": website_availability,
        "rating": rating if isinstance(rating, (int, float)) and not isinstance(rating, bool) and math.isfinite(rating) and 0 <= rating <= 5 else None,
        "review_count": review_count if isinstance(review_count, int) and not isinstance(review_count, bool) and review_count >= 0 else None,
        "business_status": status if isinstance(status, str) and status in KNOWN_STATUSES else "UNKNOWN",
        "address": place.get("formattedAddress") or "",
        "category": primary_type.get("text", "") if isinstance(primary_type, dict) else "",
        "city": address_part("locality", "administrative_area_level_2"),
        "state": address_part("administrative_area_level_1"),
        "country": address_part("country"),
        "maps_url": place.get("googleMapsUri") or maps_link(pid),
    }


def matches_filters(
    item: dict[str, Any], *, website_availability: str = "all",
    min_reviews: int | None = None, max_reviews: int | None = None,
    min_rating: float | None = None, max_rating: float | None = None,
    business_status: str = "operational_only",
) -> bool:
    """AND all requested criteria; unknown values never satisfy active ranges."""
    status = item["business_status"]
    if status == "CLOSED_PERMANENTLY":
        return False
    if business_status == "operational_only" and status != "OPERATIONAL":
        return False
    if business_status == "include_temporary" and status not in {"OPERATIONAL", "CLOSED_TEMPORARILY"}:
        return False
    if website_availability == "has_website" and item["website_availability"] != "has_website":
        return False
    if website_availability == "no_website" and item["website_availability"] != "no_website_reported":
        return False
    reviews = item["review_count"]
    if (min_reviews is not None or max_reviews is not None) and reviews is None:
        return False
    if min_reviews is not None and reviews < min_reviews:
        return False
    if max_reviews is not None and reviews > max_reviews:
        return False
    rating = item["rating"]
    if (min_rating is not None or max_rating is not None) and rating is None:
        return False
    if min_rating is not None and rating < min_rating:
        return False
    if max_rating is not None and rating > max_rating:
        return False
    return True


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    try:
        detail = resp.json().get("error", {})
    except ValueError:
        detail = {}
    message = detail.get("message") or resp.text[:200] or "Google Places request failed."
    status = resp.status_code
    if status in (401, 403):
        raise PlacesError(
            "Google rejected the API key. Check that GOOGLE_MAPS_API_KEY is correct, "
            "that Places API (New) is enabled, and that billing is on. " + message,
            502,
        )
    if status == 429:
        raise PlacesError("Google quota exceeded. Wait a minute or raise your quota in Google Cloud.", 429)
    if status == 404:
        raise PlacesError("Not found.", 404)
    if status == 400:
        raise PlacesError(f"Google could not understand the search: {message}", 400)
    raise PlacesError(f"Google Places error ({status}): {message}", 502)


def _json_object(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except (ValueError, TypeError) as exc:
        raise PlacesError("Google Places returned an invalid response.", 502) from exc
    if not isinstance(data, dict):
        raise PlacesError("Google Places returned an invalid response.", 502)
    return data


def _place_list(data: dict[str, Any]) -> list[dict[str, Any]]:
    places = data.get("places", [])
    if not isinstance(places, list) or any(not isinstance(place, dict) for place in places):
        raise PlacesError("Google Places returned an invalid response.", 502)
    return places


class PlacesClient:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = api_key
        self._client = httpx.AsyncClient(timeout=20, transport=transport)
        self._sem = asyncio.Semaphore(8)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self, mask: str) -> dict[str, str]:
        if not self.api_key:
            raise PlacesError("GOOGLE_MAPS_API_KEY is not set on the server.", 500)
        return {"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": mask, "Content-Type": "application/json"}

    async def _post(self, body: dict[str, Any], mask: str) -> dict[str, Any]:
        try:
            resp = await self._client.post(f"{BASE}/places:searchText", json=body, headers=self._headers(mask))
        except httpx.HTTPError as exc:
            raise PlacesError(f"Could not reach Google: {exc.__class__.__name__}.", 502) from exc
        _raise_for(resp)
        return _json_object(resp)

    async def _center(self, text: str) -> tuple[float, float]:
        data = await self._post({"textQuery": text, "pageSize": 1}, CENTER_MASK)
        places = _place_list(data)
        loc = places[0].get("location") if places else None
        if not isinstance(loc, dict) or not isinstance(loc.get("latitude"), (int, float)) or not isinstance(loc.get("longitude"), (int, float)):
            raise PlacesError(f"Could not find the location “{text}”. Try a more specific city or locality.", 404)
        return loc["latitude"], loc["longitude"]

    async def search(
        self,
        *,
        category: str,
        location: str,
        locality: str = "",
        state: str = "",
        country: str = "",
        keyword: str = "",
        radius_m: int | None = None,
        center_lat: float | None = None,
        center_lng: float | None = None,
        max_pages: int = 3,
        page_token: str | None = None,
        website_availability: str = "all",
        min_reviews: int | None = None,
        max_reviews: int | None = None,
        min_rating: float | None = None,
        max_rating: float | None = None,
        business_status: str = "operational_only",
    ) -> dict[str, Any]:
        """Run a text search, following next-page tokens up to max_pages."""
        place_text = ", ".join(p for p in (locality.strip(), location.strip(), state.strip(), country.strip()) if p)
        what = " ".join(p for p in (category.strip(), keyword.strip()) if p)
        body: dict[str, Any] = {"pageSize": PAGE_SIZE}
        # Text Search accepts 0.5-star steps and rounds *up*. Round the
        # requested minimum down so Google never drops a 0.1-step match;
        # the exact inclusive comparison is still enforced below.
        if min_rating is not None:
            coarse_minimum = math.floor(min_rating * 2) / 2
            if coarse_minimum > 0:
                body["minRating"] = coarse_minimum
        center = None
        if radius_m:
            lat, lng = (center_lat, center_lng) if center_lat is not None and center_lng is not None else await self._center(place_text)
            center = {"lat": lat, "lng": lng}
            dlat = radius_m / 111_320
            dlng = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
            body["textQuery"] = what
            body["locationRestriction"] = {
                "rectangle": {
                    "low": {"latitude": lat - dlat, "longitude": lng - dlng},
                    "high": {"latitude": lat + dlat, "longitude": lng + dlng},
                }
            }
        else:
            body["textQuery"] = f"{what} in {place_text}"

        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        candidate_ids: list[str] = []
        token = page_token
        pages_fetched = 0
        for _ in range(max_pages):
            if token:
                body["pageToken"] = token
            data = await self._post(body, SEARCH_MASK)
            pages_fetched += 1
            for place in _place_list(data):
                item = normalize(place, website_requested=True)
                if item["place_id"] and item["place_id"] not in seen:
                    seen.add(item["place_id"])
                    candidate_ids.append(item["place_id"])
                    if matches_filters(
                        item, website_availability=website_availability,
                        min_reviews=min_reviews, max_reviews=max_reviews,
                        min_rating=min_rating, max_rating=max_rating,
                        business_status=business_status,
                    ):
                        results.append(item)
            token = data.get("nextPageToken")
            if not token:
                break
        return {
            "results": results, "next_page_token": token, "query": body["textQuery"],
            "candidates_examined": len(candidate_ids), "candidate_place_ids": candidate_ids,
            "matched_count": len(results), "pages_fetched": pages_fetched,
            "location_center": center,
        }

    async def details(self, place_id: str) -> dict[str, Any] | None:
        """Live details for one place, or None if Google no longer knows the ID."""
        async with self._sem:
            try:
                encoded_id = quote(place_id, safe="")
                resp = await self._client.get(f"{BASE}/places/{encoded_id}", headers=self._headers(DETAILS_MASK))
            except httpx.HTTPError as exc:
                raise PlacesError(f"Could not reach Google: {exc.__class__.__name__}.", 502) from exc
        if resp.status_code == 404:
            return None
        _raise_for(resp)
        return normalize(_json_object(resp), website_requested=True)
