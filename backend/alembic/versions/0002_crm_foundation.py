"""Add CRM foundation without modifying existing Places leads.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

from app.db import Base
from app.models import Activity, Company, Contact, CRMTask, CRMUser, Deal, PipelineStage

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

STAGES = [
    "New Lead", "Researching", "Ready to Contact", "Contacted", "Responded",
    "Interested", "Meeting Scheduled", "Discovery Completed", "Quotation Sent",
    "Negotiation", "Agreement Pending", "Won", "Lost", "Nurturing",
]
TABLES = [CRMUser.__table__, Company.__table__, Contact.__table__, PipelineStage.__table__, Deal.__table__, CRMTask.__table__, Activity.__table__]


def upgrade():
    Base.metadata.create_all(op.get_bind(), tables=TABLES)
    stages = sa.table(
        "crm_pipeline_stages",
        sa.column("name", sa.String()), sa.column("position", sa.Integer()), sa.column("kind", sa.String()),
    )
    op.bulk_insert(stages, [
        {"name": name, "position": index, "kind": "won" if name == "Won" else "lost" if name == "Lost" else "open"}
        for index, name in enumerate(STAGES)
    ])


def downgrade():
    Base.metadata.drop_all(op.get_bind(), tables=list(reversed(TABLES)))
