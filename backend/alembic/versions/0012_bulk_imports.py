"""Authorized import catalog and durable bulk-discovery checkpoints.

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "crm_import_datasets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("source_label", sa.String(255), nullable=False),
        sa.Column("imported_by", sa.String(100), nullable=False),
        sa.Column("rights_statement", sa.Text(), nullable=False),
        sa.Column("storage_permitted", sa.Boolean(), nullable=False),
        sa.Column("export_permitted", sa.Boolean(), nullable=False),
        sa.Column("outreach_permitted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("records_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # Revision 0002 used current ORM metadata on fresh databases, so this
    # column/index may already be present when the full chain runs in tests.
    inspector = sa.inspect(op.get_bind())
    if "imported_dataset_id" not in {column["name"] for column in inspector.get_columns("crm_companies")}:
        op.add_column("crm_companies", sa.Column("imported_dataset_id", sa.Integer(), nullable=True))
        if op.get_bind().dialect.name != "sqlite":
            op.create_foreign_key("fk_crm_companies_imported_dataset", "crm_companies", "crm_import_datasets",
                                  ["imported_dataset_id"], ["id"])
    if "ix_crm_companies_imported_dataset_id" not in {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("crm_companies")}:
        op.create_index("ix_crm_companies_imported_dataset_id", "crm_companies", ["imported_dataset_id"])
    op.create_table(
        "crm_imported_businesses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dataset_id", sa.Integer(), sa.ForeignKey("crm_import_datasets.id"), nullable=False),
        sa.Column("source_row", sa.Integer(), nullable=False),
        sa.Column("identity_key", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(100), nullable=False, server_default=""),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("whatsapp", sa.String(100), nullable=False, server_default=""),
        sa.Column("website", sa.String(500), nullable=False, server_default=""),
        sa.Column("website_status", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("category", sa.String(150), nullable=False, server_default=""),
        sa.Column("city", sa.String(100), nullable=False, server_default=""),
        sa.Column("state", sa.String(100), nullable=False, server_default=""),
        sa.Column("country", sa.String(100), nullable=False, server_default=""),
        sa.Column("district", sa.String(100), nullable=False, server_default=""),
        sa.Column("address", sa.Text(), nullable=False, server_default=""),
        sa.Column("rating", sa.Numeric(2, 1), nullable=True),
        sa.Column("reviews_count", sa.Integer(), nullable=True),
        sa.Column("operating_status", sa.String(30), nullable=False, server_default="unknown"),
        sa.Column("place_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("crm_companies.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dataset_id", "source_row", name="uq_imported_business_source_row"),
    )
    for name in ("dataset_id", "identity_key", "city", "state", "country", "place_id", "company_id"):
        op.create_index(f"ix_crm_imported_businesses_{name}", "crm_imported_businesses", [name])
    op.create_table(
        "crm_bulk_campaigns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("dataset_id", sa.Integer(), sa.ForeignKey("crm_import_datasets.id"), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("filters_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("target_count", sa.Integer(), nullable=False),
        sa.Column("cursor_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_source", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("examined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qualified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_crm_bulk_campaigns_dataset_id", "crm_bulk_campaigns", ["dataset_id"])
    op.create_index("ix_crm_bulk_campaigns_status", "crm_bulk_campaigns", ["status"])
    op.create_table(
        "crm_bulk_candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("crm_bulk_campaigns.id"), nullable=False),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("crm_imported_businesses.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("campaign_id", "business_id", name="uq_bulk_candidate_campaign_business"),
    )
    op.create_index("ix_crm_bulk_candidates_campaign_id", "crm_bulk_candidates", ["campaign_id"])
    op.create_index("ix_crm_bulk_candidates_business_id", "crm_bulk_candidates", ["business_id"])


def downgrade():
    op.drop_table("crm_bulk_candidates")
    op.drop_table("crm_bulk_campaigns")
    op.drop_table("crm_imported_businesses")
    op.drop_index("ix_crm_companies_imported_dataset_id", table_name="crm_companies")
    op.drop_column("crm_companies", "imported_dataset_id")
    op.drop_table("crm_import_datasets")
