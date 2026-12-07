from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


RequiredSearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
OptionalSearchText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
PlaceId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=1024)


class SearchRequest(BaseModel):
    category: RequiredSearchText
    location: RequiredSearchText
    locality: OptionalSearchText = ""
    state: OptionalSearchText = ""
    country: OptionalSearchText = ""
    keyword: OptionalSearchText = ""
    radius_m: int | None = Field(default=None, ge=500, le=50000)
    center_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    center_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    max_pages: int = Field(default=3, ge=1, le=3)
    page_token: str | None = Field(default=None, max_length=2048)
    website_availability: Literal["all", "has_website", "no_website"] = "all"
    min_reviews: int | None = Field(default=None, ge=0)
    max_reviews: int | None = Field(default=None, ge=0)
    min_rating: float | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    max_rating: float | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    business_status: Literal["operational_only", "include_temporary", "all"] = "operational_only"

    @model_validator(mode="after")
    def valid_ranges(self):
        if self.min_reviews is not None and self.max_reviews is not None and self.min_reviews > self.max_reviews:
            raise ValueError("Minimum reviews cannot exceed maximum reviews.")
        if self.min_rating is not None and self.max_rating is not None and self.min_rating > self.max_rating:
            raise ValueError("Minimum rating cannot exceed maximum rating.")
        if (self.center_lat is None) != (self.center_lng is None):
            raise ValueError("Both location center coordinates are required together.")
        if self.center_lat is not None and (self.radius_m is None or not self.page_token):
            raise ValueError("A location center can only be reused with a radius and page token.")
        return self


class SaveRequest(BaseModel):
    place_ids: list[PlaceId] = Field(min_length=1, max_length=200)


class LeadDetailsRequest(BaseModel):
    lead_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=10)


class NotesUpdate(BaseModel):
    notes: str = Field(max_length=5000)


class BulkDelete(BaseModel):
    ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=500)


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    place_id: str
    company_id: int | None = None
    contact_id: int | None = None
    notes: str
    created_at: datetime


class ExportRequest(BaseModel):
    format: Literal["csv", "xlsx"]
    scope: Literal["results", "selected", "saved", "saved_selected", "companies", "companies_selected", "contacts", "contacts_selected", "bulk_filtered", "bulk_selected"]
    place_ids: list[PlaceId] = Field(default_factory=list, max_length=500)
    lead_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=500)
    company_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=500)
    contact_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=500)
    campaign_id: int = Field(default=0, ge=0)
    business_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=500)
    q: str = Field(default="", max_length=200)
    category: str = Field(default="", max_length=150)
    city: str = Field(default="", max_length=100)
    sales_status: str = Field(default="", max_length=40)
    website_status: Literal["all", "listed", "not_listed", "unknown"] = "all"
    label: str = Field(default="", max_length=120)
