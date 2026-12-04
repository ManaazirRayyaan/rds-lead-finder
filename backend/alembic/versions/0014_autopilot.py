"""Durable AutoPilot configuration, runs, qualification and editable drafts.

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("crm_autopilot_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("weights_json", sa.Text(), nullable=False))
    op.create_table("crm_autopilot_campaigns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("frequency_days", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_release", sa.String(50), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_autopilot_campaign_due", "crm_autopilot_campaigns", ["enabled", "next_run_at"])
    op.create_table("crm_autopilot_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_autopilot_campaigns.id"), nullable=False),
        sa.Column("bulk_campaign_id", sa.Integer(), sa.ForeignKey("crm_bulk_campaigns.id"), unique=True, nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("cursor_id", sa.Integer(), nullable=False),
        sa.Column("discovered", sa.Integer(), nullable=False),
        sa.Column("scored", sa.Integer(), nullable=False),
        sa.Column("high", sa.Integer(), nullable=False),
        sa.Column("medium", sa.Integer(), nullable=False),
        sa.Column("imported", sa.Integer(), nullable=False),
        sa.Column("drafts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_autopilot_runs_campaign", "crm_autopilot_runs", ["campaign_id"])
    op.create_table("crm_qualified_leads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_autopilot_campaigns.id"), nullable=False),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("crm_autopilot_runs.id"), nullable=False),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("crm_imported_businesses.id"), nullable=False),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("crm_companies.id"), nullable=True),
        sa.Column("auto_imported", sa.Boolean(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("priority", sa.String(30), nullable=False),
        sa.Column("reasons_json", sa.Text(), nullable=False),
        sa.Column("service_name", sa.String(150), nullable=False),
        sa.Column("email_subject", sa.String(255), nullable=False),
        sa.Column("email_body", sa.Text(), nullable=False),
        sa.Column("whatsapp_body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("campaign_id", "business_id", name="uq_qualified_campaign_business"))
    op.create_index("ix_qualified_review", "crm_qualified_leads", ["status", "score"])
    op.create_table("crm_import_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("idempotency_key", sa.String(100), unique=True, nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_bulk_campaigns.id"), nullable=True),
        sa.Column("ids_json", sa.Text(), nullable=False),
        sa.Column("failed_ids_json", sa.Text(), nullable=False),
        sa.Column("cursor", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("existing", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_crm_import_jobs_owner", "crm_import_jobs", ["owner"])
    op.create_index("ix_crm_import_jobs_status", "crm_import_jobs", ["status"])


def downgrade():
    op.drop_table("crm_import_jobs")
    op.drop_table("crm_qualified_leads")
    op.drop_table("crm_autopilot_runs")
    op.drop_table("crm_autopilot_campaigns")
    op.drop_table("crm_autopilot_settings")
