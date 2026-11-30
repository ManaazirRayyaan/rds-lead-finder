"""Give manual WhatsApp submissions a durable idempotency key.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_whatsapp_messages")}
    if "client_request_id" not in columns:
        op.add_column("crm_whatsapp_messages", sa.Column("client_request_id", sa.String(100), nullable=True))
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("crm_whatsapp_messages")}
    if "ix_crm_whatsapp_messages_client_request_id" not in indexes:
        op.create_index("ix_crm_whatsapp_messages_client_request_id", "crm_whatsapp_messages", ["client_request_id"], unique=True)


def downgrade():
    op.drop_index("ix_crm_whatsapp_messages_client_request_id", table_name="crm_whatsapp_messages")
    op.drop_column("crm_whatsapp_messages", "client_request_id")
