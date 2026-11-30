"""Track independently entered business-profile and contact provenance.

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    company_columns = {column["name"] for column in sa.inspect(bind).get_columns("crm_companies")}
    contact_columns = {column["name"] for column in sa.inspect(bind).get_columns("crm_contacts")}
    if "profile_data_source" not in company_columns:
        op.add_column("crm_companies", sa.Column("profile_data_source", sa.String(500), nullable=False, server_default=""))
    if "data_source" not in contact_columns:
        op.add_column("crm_contacts", sa.Column("data_source", sa.String(500), nullable=False, server_default=""))


def downgrade():
    op.drop_column("crm_contacts", "data_source")
    op.drop_column("crm_companies", "profile_data_source")
