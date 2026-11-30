"""Require a separate recorded WhatsApp opt-in.

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_contacts")}
    if "whatsapp_consent" not in existing:
        op.add_column("crm_contacts", sa.Column("whatsapp_consent", sa.Boolean(), nullable=False, server_default=sa.false()))
    if "whatsapp_consent_note" not in existing:
        op.add_column("crm_contacts", sa.Column("whatsapp_consent_note", sa.Text(), nullable=False, server_default=""))


def downgrade():
    op.drop_column("crm_contacts", "whatsapp_consent_note")
    op.drop_column("crm_contacts", "whatsapp_consent")
