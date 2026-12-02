"""Add source-aware Overture discovery checkpoints without changing CRM records.

Revision ID: 0013
Revises: 0012
"""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def _add(table, column):
    if column.name not in {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}:
        op.add_column(table, column)


def upgrade():
    _add("crm_companies", sa.Column("source_metadata", sa.Text(), nullable=False, server_default=""))
    _add("crm_import_datasets", sa.Column("provider", sa.String(40), nullable=False, server_default="authorized_import"))
    _add("crm_import_datasets", sa.Column("provider_release", sa.String(50), nullable=False, server_default=""))
    _add("crm_imported_businesses", sa.Column("external_id", sa.String(255), nullable=True))
    _add("crm_imported_businesses", sa.Column("source_metadata", sa.Text(), nullable=False, server_default=""))
    for column in (
        sa.Column("provider", sa.String(40), nullable=False, server_default="authorized_import"),
        sa.Column("provider_release", sa.String(50), nullable=False, server_default=""),
        sa.Column("boundary_wkb", sa.LargeBinary(), nullable=True),
        sa.Column("tile_grid_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tile_cursor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_tiles", sa.Integer(), nullable=False, server_default="0"),
    ):
        _add("crm_bulk_campaigns", column)
    if "ix_crm_import_datasets_provider" not in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("crm_import_datasets")}:
        op.create_index("ix_crm_import_datasets_provider", "crm_import_datasets", ["provider"])
    if "uq_imported_business_external_id" not in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("crm_imported_businesses")}:
        op.create_index("uq_imported_business_external_id", "crm_imported_businesses", ["dataset_id", "external_id"], unique=True)


def downgrade():
    op.drop_index("uq_imported_business_external_id", table_name="crm_imported_businesses")
    op.drop_index("ix_crm_import_datasets_provider", table_name="crm_import_datasets")
    for name in ("provider", "provider_release", "boundary_wkb", "tile_grid_json", "tile_cursor", "max_tiles"):
        op.drop_column("crm_bulk_campaigns", name)
    for name in ("external_id", "source_metadata"):
        op.drop_column("crm_imported_businesses", name)
    for name in ("provider", "provider_release"):
        op.drop_column("crm_import_datasets", name)
    op.drop_column("crm_companies", "source_metadata")
