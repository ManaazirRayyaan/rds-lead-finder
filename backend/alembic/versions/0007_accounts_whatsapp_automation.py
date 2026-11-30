"""Account settings, consent evidence, WhatsApp events, and discovery campaigns.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("crm_account_profiles",
        sa.Column("username", sa.String(100), primary_key=True),
        sa.Column("display_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("first_name", sa.String(100), nullable=False, server_default=""),
        sa.Column("last_name", sa.String(100), nullable=False, server_default=""),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("avatar", sa.LargeBinary(), nullable=True),
        sa.Column("avatar_mime", sa.String(50), nullable=False, server_default=""),
        sa.Column("password_hash_override", sa.Text(), nullable=False, server_default=""),
        sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("crm_business_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False, server_default="Rayyaan Digital Studio"),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("phone", sa.String(100), nullable=False, server_default=""),
        sa.Column("website", sa.String(500), nullable=False, server_default=""),
        sa.Column("address", sa.Text(), nullable=False, server_default=""),
        sa.Column("country", sa.String(100), nullable=False, server_default="India"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("timezone", sa.String(100), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("email_signature", sa.Text(), nullable=False, server_default=""),
        sa.Column("quotation_branding", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposal_branding", sa.Text(), nullable=False, server_default=""),
        sa.Column("logo", sa.LargeBinary(), nullable=True),
        sa.Column("logo_mime", sa.String(50), nullable=False, server_default=""),
    )
    contact_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_contacts")}
    for name, typ, default in (
        ("whatsapp_consent_at", sa.DateTime(timezone=True), None),
        ("whatsapp_consent_source", sa.String(255), ""),
        ("whatsapp_consent_scope", sa.String(255), ""),
        ("whatsapp_consent_evidence", sa.Text(), ""),
        ("whatsapp_opted_out", sa.Boolean(), "false"),
    ):
        if name not in contact_columns:
            op.add_column("crm_contacts", sa.Column(name, typ, nullable=default is None, server_default=default))
    gmail_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_gmail_connections")}
    if "last_success_at" not in gmail_columns:
        op.add_column("crm_gmail_connections", sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True))
    if "last_error" not in gmail_columns:
        op.add_column("crm_gmail_connections", sa.Column("last_error", sa.Text(), nullable=False, server_default=""))
    op.create_table("crm_whatsapp_integration",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("meta_business_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("waba_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("phone_number_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("access_token_encrypted", sa.Text(), nullable=False),
        sa.Column("app_secret_encrypted", sa.Text(), nullable=False),
        sa.Column("verify_token_encrypted", sa.Text(), nullable=False),
        sa.Column("graph_version", sa.String(20), nullable=False, server_default="v23.0"),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("crm_whatsapp_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_message_id", sa.String(255), unique=True, nullable=True),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("crm_contacts.id"), nullable=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("crm_companies.id"), nullable=True),
        sa.Column("phone", sa.String(100), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("message_type", sa.String(30), nullable=False, server_default="text"),
        sa.Column("template_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False, server_default="received"),
        sa.Column("classification", sa.String(40), nullable=False, server_default="unclear"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_whatsapp_messages_provider_message_id", "crm_whatsapp_messages", ["provider_message_id"])
    op.create_index("ix_crm_whatsapp_messages_contact_id", "crm_whatsapp_messages", ["contact_id"])
    op.create_table("crm_whatsapp_webhook_events",
        sa.Column("event_key", sa.String(300), primary_key=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("crm_automation_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("emergency_stop", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("production_sending_enabled", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_table("crm_discovery_campaigns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("filters_json", sa.Text(), nullable=False),
        sa.Column("service_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("assigned_to", sa.String(100), nullable=False, server_default=""),
        sa.Column("mode", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("max_api_requests", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_qualifying_leads", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("frequency_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("crm_discovery_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_discovery_campaigns.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("api_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("examined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qualified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_discovery_runs_campaign_id", "crm_discovery_runs", ["campaign_id"])
    op.create_table("crm_discovered_prospects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_discovery_campaigns.id"), nullable=False),
        sa.Column("place_id", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="review"),
        sa.Column("assigned_to", sa.String(100), nullable=False, server_default=""),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("place_id"),
    )
    op.create_index("ix_crm_discovered_prospects_campaign_id", "crm_discovered_prospects", ["campaign_id"])
    op.create_index("ix_crm_discovered_prospects_place_id", "crm_discovered_prospects", ["place_id"])


def downgrade():
    op.drop_table("crm_discovered_prospects")
    op.drop_table("crm_discovery_runs")
    op.drop_table("crm_discovery_campaigns")
    op.drop_table("crm_automation_settings")
    op.drop_table("crm_whatsapp_webhook_events")
    op.drop_table("crm_whatsapp_messages")
    op.drop_table("crm_whatsapp_integration")
    for name in ("whatsapp_opted_out", "whatsapp_consent_evidence", "whatsapp_consent_scope", "whatsapp_consent_source", "whatsapp_consent_at"):
        op.drop_column("crm_contacts", name)
    op.drop_column("crm_gmail_connections", "last_error")
    op.drop_column("crm_gmail_connections", "last_success_at")
    op.drop_table("crm_business_settings")
    op.drop_table("crm_account_profiles")
