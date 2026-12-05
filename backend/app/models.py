from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Lead(Base):
    """A saved lead.

    Google's Places terms let us keep only the Place ID indefinitely, so this table
    holds the Place ID and your own notes. Name, phone, website and address are
    fetched live from Google whenever a lead is displayed.
    """

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    place_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True, index=True)
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CRMUser(Base):
    __tablename__ = "crm_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AccountProfile(Base):
    __tablename__ = "crm_account_profiles"

    username: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(150), default="")
    first_name: Mapped[str] = mapped_column(String(100), default="")
    last_name: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    avatar: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    avatar_mime: Mapped[str] = mapped_column(String(50), default="")
    password_hash_override: Mapped[str] = mapped_column(Text, default="")
    session_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class BusinessSettings(Base):
    __tablename__ = "crm_business_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="Rayyaan Digital Studio")
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(100), default="")
    website: Mapped[str] = mapped_column(String(500), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    country: Mapped[str] = mapped_column(String(100), default="India")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    timezone: Mapped[str] = mapped_column(String(100), default="Asia/Kolkata")
    email_signature: Mapped[str] = mapped_column(Text, default="")
    quotation_branding: Mapped[str] = mapped_column(Text, default="")
    proposal_branding: Mapped[str] = mapped_column(Text, default="")
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    logo_mime: Mapped[str] = mapped_column(String(50), default="")


class Company(Base):
    __tablename__ = "crm_companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    place_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    # A legacy Place-ID placeholder is not a converted CRM company.
    crm_saved: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    imported_dataset_id: Mapped[int | None] = mapped_column(ForeignKey("crm_import_datasets.id"), nullable=True, index=True)
    website: Mapped[str] = mapped_column(String(500), default="")
    industry: Mapped[str] = mapped_column(String(150), default="")
    category: Mapped[str] = mapped_column(String(150), default="", server_default="")
    website_status: Mapped[str] = mapped_column(String(20), default="", server_default="")
    rating: Mapped[float | None] = mapped_column(Numeric(2, 1), nullable=True)
    reviews_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operating_status: Mapped[str] = mapped_column(String(30), default="", server_default="")
    metrics_data_source: Mapped[str] = mapped_column(String(500), default="", server_default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(100), default="")
    contact_data_source: Mapped[str] = mapped_column(String(500), default="", server_default="")
    profile_data_source: Mapped[str] = mapped_column(String(500), default="", server_default="")
    country: Mapped[str] = mapped_column(String(100), default="")
    state: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(100), default="manual")
    source_metadata: Mapped[str] = mapped_column(Text, default="", server_default="")
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    stage: Mapped[str] = mapped_column(String(50), default="New Lead")
    sales_status: Mapped[str] = mapped_column(String(40), default="New", server_default="New", nullable=False)
    sales_status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    tags: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Contact(Base):
    __tablename__ = "crm_contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    contact_type: Mapped[str] = mapped_column(String(20), default="person", server_default="person")
    first_name: Mapped[str] = mapped_column(String(150))
    last_name: Mapped[str] = mapped_column(String(150), default="")
    job_title: Mapped[str] = mapped_column(String(150), default="")
    email: Mapped[str] = mapped_column(String(255), default="", index=True)
    phone: Mapped[str] = mapped_column(String(100), default="")
    whatsapp: Mapped[str] = mapped_column(String(100), default="")
    data_source: Mapped[str] = mapped_column(String(500), default="", server_default="")
    preferred_channel: Mapped[str] = mapped_column(String(30), default="email")
    timezone: Mapped[str] = mapped_column(String(100), default="")
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    whatsapp_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    whatsapp_consent_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    whatsapp_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    whatsapp_consent_source: Mapped[str] = mapped_column(String(255), default="", server_default="")
    whatsapp_consent_scope: Mapped[str] = mapped_column(String(255), default="", server_default="")
    whatsapp_consent_evidence: Mapped[str] = mapped_column(Text, default="", server_default="")
    whatsapp_opted_out: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class PipelineStage(Base):
    __tablename__ = "crm_pipeline_stages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), default="open")


class Deal(Base):
    __tablename__ = "crm_deals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("crm_companies.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    stage_id: Mapped[int] = mapped_column(ForeignKey("crm_pipeline_stages.id"), index=True)
    value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    probability: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    service: Mapped[str] = mapped_column(String(150), default="")
    project_scope: Mapped[str] = mapped_column(Text, default="", server_default="")
    agreed_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    project_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expected_delivery: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    related_proposal: Mapped[str] = mapped_column(String(500), default="", server_default="")
    related_quotation: Mapped[str] = mapped_column(String(500), default="", server_default="")
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    expected_close: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_action: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    stage_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CRMTask(Base):
    __tablename__ = "crm_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True)
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("crm_deals.id"), nullable=True)
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Activity(Base):
    __tablename__ = "crm_activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(80))
    detail: Mapped[str] = mapped_column(Text, default="")
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True)
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("crm_deals.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Engagement(Base):
    """Append-only, user-confirmed outreach and conversation history."""

    __tablename__ = "crm_engagements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("crm_companies.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    channel: Mapped[str] = mapped_column(String(30), default="")
    source: Mapped[str] = mapped_column(String(20), default="manual")
    status: Mapped[str] = mapped_column(String(30), default="confirmed")
    actor: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(100), default="")
    summary: Mapped[str] = mapped_column(String(500), default="")
    message_text: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(String(50), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    next_action: Mapped[str] = mapped_column(String(500), default="")
    reason: Mapped[str] = mapped_column(String(500), default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)


class EmailTemplate(Base):
    __tablename__ = "crm_email_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True)
    category: Mapped[str] = mapped_column(String(80), default="outreach")
    channel: Mapped[str] = mapped_column(String(20), default="email", server_default="email")
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class GmailConnection(Base):
    __tablename__ = "crm_gmail_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    email: Mapped[str] = mapped_column(String(255))
    refresh_token_encrypted: Mapped[str] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")


class EmailMessage(Base):
    __tablename__ = "crm_email_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("crm_contacts.id"), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    deal_id: Mapped[int | None] = mapped_column(ForeignKey("crm_deals.id"), nullable=True)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("crm_email_templates.id"), nullable=True)
    sender: Mapped[str] = mapped_column(String(255))
    recipient: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    provider_message_id: Mapped[str] = mapped_column(String(255), default="")
    provider_thread_id: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(30), default="sent")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WhatsAppIntegration(Base):
    __tablename__ = "crm_whatsapp_integration"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meta_business_id: Mapped[str] = mapped_column(String(100), default="")
    waba_id: Mapped[str] = mapped_column(String(100), default="")
    phone_number_id: Mapped[str] = mapped_column(String(100), default="")
    access_token_encrypted: Mapped[str] = mapped_column(Text)
    app_secret_encrypted: Mapped[str] = mapped_column(Text)
    verify_token_encrypted: Mapped[str] = mapped_column(Text)
    graph_version: Mapped[str] = mapped_column(String(20), default="v23.0")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WhatsAppMessage(Base):
    __tablename__ = "crm_whatsapp_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_message_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=True, index=True)
    client_request_id: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True, index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("crm_contacts.id"), nullable=True, index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True)
    phone: Mapped[str] = mapped_column(String(100))
    direction: Mapped[str] = mapped_column(String(10))
    message_type: Mapped[str] = mapped_column(String(30), default="text")
    template_name: Mapped[str] = mapped_column(String(150), default="")
    purpose: Mapped[str] = mapped_column(String(30), default="general", server_default="general")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="received")
    classification: Mapped[str] = mapped_column(String(40), default="unclear")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WhatsAppWebhookEvent(Base):
    __tablename__ = "crm_whatsapp_webhook_events"

    event_key: Mapped[str] = mapped_column(String(300), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AutomationSettings(Base):
    __tablename__ = "crm_automation_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=True)
    production_sending_enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class DiscoveryCampaign(Base):
    __tablename__ = "crm_discovery_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    filters_json: Mapped[str] = mapped_column(Text)
    service_name: Mapped[str] = mapped_column(String(150), default="")
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    mode: Mapped[str] = mapped_column(String(20), default="manual")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    max_api_requests: Mapped[int] = mapped_column(Integer, default=1)
    max_qualifying_leads: Mapped[int] = mapped_column(Integer, default=20)
    frequency_hours: Mapped[int] = mapped_column(Integer, default=24)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DiscoveryRun(Base):
    __tablename__ = "crm_discovery_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("crm_discovery_campaigns.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    api_requests: Mapped[int] = mapped_column(Integer, default=0)
    examined: Mapped[int] = mapped_column(Integer, default=0)
    qualified: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DiscoveredProspect(Base):
    __tablename__ = "crm_discovered_prospects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("crm_discovery_campaigns.id"), index=True)
    place_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="review")
    assigned_to: Mapped[str] = mapped_column(String(100), default="")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ImportDataset(Base):
    """User-attested independent data; never a cache of Google Places content."""

    __tablename__ = "crm_import_datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), default="authorized_import", server_default="authorized_import", index=True)
    provider_release: Mapped[str] = mapped_column(String(50), default="", server_default="")
    name: Mapped[str] = mapped_column(String(150))
    source_label: Mapped[str] = mapped_column(String(255))
    imported_by: Mapped[str] = mapped_column(String(100))
    rights_statement: Mapped[str] = mapped_column(Text)
    storage_permitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    export_permitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outreach_permitted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    records_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ImportedBusiness(Base):
    __tablename__ = "crm_imported_businesses"
    __table_args__ = (UniqueConstraint("dataset_id", "source_row", name="uq_imported_business_source_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("crm_import_datasets.id"), index=True)
    source_row: Mapped[int] = mapped_column(Integer)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_metadata: Mapped[str] = mapped_column(Text, default="", server_default="")
    identity_key: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    whatsapp: Mapped[str] = mapped_column(String(100), default="")
    website: Mapped[str] = mapped_column(String(500), default="")
    website_status: Mapped[str] = mapped_column(String(20), default="unknown")
    category: Mapped[str] = mapped_column(String(150), default="")
    city: Mapped[str] = mapped_column(String(100), default="", index=True)
    state: Mapped[str] = mapped_column(String(100), default="", index=True)
    country: Mapped[str] = mapped_column(String(100), default="", index=True)
    district: Mapped[str] = mapped_column(String(100), default="")
    address: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[float | None] = mapped_column(Numeric(2, 1), nullable=True)
    reviews_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operating_status: Mapped[str] = mapped_column(String(30), default="unknown")
    place_id: Mapped[str] = mapped_column(String(255), default="", index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class BulkCampaign(Base):
    __tablename__ = "crm_bulk_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), default="authorized_import", server_default="authorized_import")
    provider_release: Mapped[str] = mapped_column(String(50), default="", server_default="")
    boundary_wkb: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    tile_grid_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    tile_cursor: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_tiles: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    name: Mapped[str] = mapped_column(String(150))
    dataset_id: Mapped[int] = mapped_column(ForeignKey("crm_import_datasets.id"), index=True)
    owner: Mapped[str] = mapped_column(String(100))
    filters_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    target_count: Mapped[int] = mapped_column(Integer)
    cursor_id: Mapped[int] = mapped_column(Integer, default=0)
    total_source: Mapped[int] = mapped_column(Integer, default=0)
    examined: Mapped[int] = mapped_column(Integer, default=0)
    qualified: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class BulkCandidate(Base):
    __tablename__ = "crm_bulk_candidates"
    __table_args__ = (UniqueConstraint("campaign_id", "business_id", name="uq_bulk_candidate_campaign_business"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("crm_bulk_campaigns.id"), index=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("crm_imported_businesses.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AutoPilotSettings(Base):
    __tablename__ = "crm_autopilot_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    weights_json: Mapped[str] = mapped_column(Text, default='{"website":25,"contact":25,"industry":25,"geography":10,"quality":15}')


class AutoPilotCampaign(Base):
    __tablename__ = "crm_autopilot_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    config_json: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    frequency_days: Mapped[int] = mapped_column(Integer, default=1)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_release: Mapped[str] = mapped_column(String(50), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AutoPilotRun(Base):
    __tablename__ = "crm_autopilot_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("crm_autopilot_campaigns.id"), index=True)
    bulk_campaign_id: Mapped[int | None] = mapped_column(ForeignKey("crm_bulk_campaigns.id"), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="starting", index=True)
    cursor_id: Mapped[int] = mapped_column(Integer, default=0)
    discovered: Mapped[int] = mapped_column(Integer, default=0)
    scored: Mapped[int] = mapped_column(Integer, default=0)
    high: Mapped[int] = mapped_column(Integer, default=0)
    medium: Mapped[int] = mapped_column(Integer, default=0)
    imported: Mapped[int] = mapped_column(Integer, default=0)
    drafts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QualifiedLead(Base):
    __tablename__ = "crm_qualified_leads"
    __table_args__ = (UniqueConstraint("campaign_id", "business_id", name="uq_qualified_campaign_business"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("crm_autopilot_campaigns.id"), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("crm_autopilot_runs.id"), index=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("crm_imported_businesses.id"), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("crm_companies.id"), nullable=True)
    auto_imported: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[int] = mapped_column(Integer)
    priority: Mapped[str] = mapped_column(String(30))
    reasons_json: Mapped[str] = mapped_column(Text)
    service_name: Mapped[str] = mapped_column(String(150), default="Website Development")
    email_subject: Mapped[str] = mapped_column(String(255), default="")
    email_body: Mapped[str] = mapped_column(Text, default="")
    whatsapp_body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="review", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CRMImportJob(Base):
    __tablename__ = "crm_import_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    owner: Mapped[str] = mapped_column(String(100), index=True)
    source: Mapped[str] = mapped_column(String(20))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("crm_bulk_campaigns.id"), nullable=True)
    ids_json: Mapped[str] = mapped_column(Text)
    failed_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer)
    created: Mapped[int] = mapped_column(Integer, default=0)
    existing: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
