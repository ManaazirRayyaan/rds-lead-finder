"""Distinguish saved-lead bookmarks from actual CRM conversions.

Revision ID: 0011
Revises: 0010
"""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("crm_companies")}
    if "crm_saved" not in columns:
        op.add_column("crm_companies", sa.Column("crm_saved", sa.Boolean(), nullable=False, server_default=sa.true()))

    # Keep every row and relationship. Only unedited, unreferenced Place-ID
    # shells created by the old bookmark workflow are reclassified. A company
    # with even an internal note or any activity remains a CRM record.
    bind.execute(sa.text("""
        UPDATE crm_companies SET crm_saved = false
        WHERE source = 'Google Maps Place ID'
          AND name = '' AND website = '' AND industry = '' AND category = ''
          AND website_status = '' AND rating IS NULL AND reviews_count IS NULL
          AND operating_status = '' AND email = '' AND phone = ''
          AND country = '' AND state = '' AND city = '' AND address = ''
          AND tags = '' AND notes = '' AND profile_data_source = ''
          AND contact_data_source = '' AND metrics_data_source = ''
          AND NOT EXISTS (SELECT 1 FROM crm_contacts c WHERE c.company_id = crm_companies.id)
          AND NOT EXISTS (SELECT 1 FROM crm_deals d WHERE d.company_id = crm_companies.id)
          AND NOT EXISTS (SELECT 1 FROM crm_tasks t WHERE t.company_id = crm_companies.id)
          AND NOT EXISTS (SELECT 1 FROM crm_activities a WHERE a.company_id = crm_companies.id)
    """))


def downgrade():
    op.drop_column("crm_companies", "crm_saved")
