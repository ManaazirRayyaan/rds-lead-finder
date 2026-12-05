"""Contact sales workspace and append-only manual engagement history.

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    company_columns = {column["name"] for column in inspector.get_columns("crm_companies")}
    for column in (
        sa.Column("sales_status", sa.String(40), nullable=False, server_default="New"),
        sa.Column("sales_status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
    ):
        if column.name not in company_columns:
            op.add_column("crm_companies", column)
    op.execute("UPDATE crm_companies SET sales_status = CASE "
               "WHEN stage = 'Won' THEN 'Project Finalized' "
               "WHEN stage = 'Lost' THEN 'Not Interested' "
               "WHEN stage IN ('Contacted', 'Responded', 'Interested', 'Meeting Scheduled', 'Negotiation') THEN stage "
               "WHEN stage = 'Quotation Sent' THEN 'Proposal Sent' "
               "ELSE 'New' END")
    deal_columns = {column["name"] for column in inspector.get_columns("crm_deals")}
    for column in (
        sa.Column("project_scope", sa.Text(), nullable=False, server_default=""),
        sa.Column("agreed_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("project_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expected_delivery", sa.DateTime(timezone=True), nullable=True),
        sa.Column("related_proposal", sa.String(500), nullable=False, server_default=""),
        sa.Column("related_quotation", sa.String(500), nullable=False, server_default=""),
    ):
        if column.name not in deal_columns:
            op.add_column("crm_deals", column)
    op.add_column("crm_whatsapp_messages", sa.Column("purpose", sa.String(30), nullable=False, server_default="general"))
    op.create_table("crm_engagements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("crm_companies.id"), nullable=False),
        sa.Column("contact_id", sa.Integer(), sa.ForeignKey("crm_contacts.id"), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("phone", sa.String(100), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(50), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("next_action", sa.String(500), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_crm_engagement_idempotency_key"))
    op.create_index("ix_crm_engagements_company_id", "crm_engagements", ["company_id"])
    op.create_index("ix_crm_engagements_contact_id", "crm_engagements", ["contact_id"])
    op.create_index("ix_crm_engagements_action", "crm_engagements", ["action"])
    op.create_index("ix_crm_engagements_recent", "crm_engagements", ["company_id", "occurred_at"])


def downgrade():
    op.drop_index("ix_crm_engagements_recent", table_name="crm_engagements")
    op.drop_index("ix_crm_engagements_action", table_name="crm_engagements")
    op.drop_index("ix_crm_engagements_contact_id", table_name="crm_engagements")
    op.drop_index("ix_crm_engagements_company_id", table_name="crm_engagements")
    op.drop_table("crm_engagements")
    op.drop_column("crm_whatsapp_messages", "purpose")
    for column in ("related_quotation", "related_proposal", "expected_delivery", "project_start", "agreed_value", "project_scope"):
        op.drop_column("crm_deals", column)
    for column in ("archived", "sales_status_changed_at", "sales_status"):
        op.drop_column("crm_companies", column)
