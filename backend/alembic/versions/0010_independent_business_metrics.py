"""Add explicitly sourced CRM business details; never copy Places listing data.

Revision ID: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("crm_companies")}
    columns = [
        sa.Column("category", sa.String(150), nullable=False, server_default=""),
        sa.Column("website_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("rating", sa.Numeric(2, 1), nullable=True),
        sa.Column("reviews_count", sa.Integer(), nullable=True),
        sa.Column("operating_status", sa.String(30), nullable=False, server_default=""),
        sa.Column("metrics_data_source", sa.String(500), nullable=False, server_default=""),
    ]
    for column in columns:
        if column.name not in existing:
            op.add_column("crm_companies", column)
    templates = sa.table("crm_email_templates", *[
        sa.column("name", sa.String()), sa.column("category", sa.String()), sa.column("channel", sa.String()),
        sa.column("subject", sa.String()), sa.column("body", sa.Text()),
        sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)),
    ])
    defaults = [
        ("Salon Website Development", "salon", "email", "Digital ideas for {{company.name}}", "Hello {{contact.first_name}},\n\nI came across {{company.name}} and wanted to introduce Rayyaan Digital Studio. We build websites and digital experiences for businesses. If a website project is on your roadmap, I would love to learn about your goals.\n\nBest regards,\n{{sender.company}}"),
        ("Salon Appointment Booking", "salon", "email", "Online booking ideas for {{company.name}}", "Hello {{contact.first_name}},\n\nRayyaan Digital Studio helps businesses create clear online customer journeys. If online appointment booking is relevant for {{company.name}}, would you be open to a short conversation?\n\nBest regards,\n{{sender.company}}"),
        ("Salon WhatsApp Introduction", "salon", "whatsapp", "", "Hello {{contact.first_name}},\n\nI came across {{company.name}} and wanted to introduce Rayyaan Digital Studio. We help businesses with websites, branding, and digital marketing. Would you be open to a brief conversation?"),
    ]
    existing_names = set(op.get_bind().execute(sa.select(templates.c.name)).scalars())
    now = datetime.now(timezone.utc)
    for name, category, channel, subject, body in defaults:
        if name not in existing_names:
            op.get_bind().execute(sa.insert(templates).values(name=name, category=category, channel=channel,
                                                             subject=subject, body=body, created_at=now, updated_at=now))


def downgrade():
    for name in ("metrics_data_source", "operating_status", "reviews_count", "rating", "website_status", "category"):
        op.drop_column("crm_companies", name)
