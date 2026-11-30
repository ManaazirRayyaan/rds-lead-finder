"""Record an independent source before company details create a contact.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_companies")}
    if "contact_data_source" not in existing:
        op.add_column("crm_companies", sa.Column("contact_data_source", sa.String(500), nullable=False, server_default=""))


def downgrade():
    op.drop_column("crm_companies", "contact_data_source")
