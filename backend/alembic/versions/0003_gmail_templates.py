"""Add email templates, encrypted Gmail connection, and sent-message records.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

from app.db import Base
from app.models import EmailMessage, EmailTemplate, GmailConnection

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = [EmailTemplate.__table__, GmailConnection.__table__, EmailMessage.__table__]
TEMPLATES = [
    ("Initial introduction", "outreach", "Introducing Rayyaan Digital Studio to {{company.name}}", "Hi {{contact.first_name}},\n\nI wanted to introduce Rayyaan Digital Studio. We help businesses build a stronger digital presence. Would you be open to a brief conversation?\n\nBest regards,\n{{sender.name}}\nRayyaan Digital Studio"),
    ("Digital service pitch", "outreach", "Ideas for {{company.name}}", "Hi {{contact.first_name}},\n\nRayyaan Digital Studio can help {{company.name}} with {{service.name}}. I would be glad to share a few ideas tailored to your goals.\n\nBest regards,\n{{sender.name}}"),
    ("Website development offer", "outreach", "A website opportunity for {{company.name}}", "Hi {{contact.first_name}},\n\nWe design and develop websites that make it easier for customers to understand and contact a business. May I send you a few ideas for {{company.name}}?\n\nBest regards,\n{{sender.name}}"),
    ("Digital marketing proposal", "outreach", "Digital growth for {{company.name}}", "Hi {{contact.first_name}},\n\nWe would love to discuss a digital marketing plan for {{company.name}}. If useful, I can prepare a short proposal.\n\nBest regards,\n{{sender.name}}"),
    ("First follow-up", "follow-up", "Following up with {{company.name}}", "Hi {{contact.first_name}},\n\nJust checking whether you had a chance to read my previous note. Happy to answer any questions.\n\nBest regards,\n{{sender.name}}"),
    ("Second follow-up", "follow-up", "One last check-in", "Hi {{contact.first_name}},\n\nI wanted to check in once more. If now is not the right time, no problem. You are welcome to reach out when it is.\n\nBest regards,\n{{sender.name}}"),
    ("Meeting confirmation", "meeting", "Confirming our meeting with {{company.name}}", "Hi {{contact.first_name}},\n\nLooking forward to our meeting on {{meeting.date}}. Please let me know if you need to adjust the time.\n\nBest regards,\n{{sender.name}}"),
    ("Quotation delivery", "sales", "Quotation for {{company.name}}", "Hi {{contact.first_name}},\n\nPlease find the quotation we discussed. Let me know if you would like any changes to the scope.\n\nBest regards,\n{{sender.name}}"),
    ("Agreement delivery", "sales", "Agreement for {{company.name}}", "Hi {{contact.first_name}},\n\nI am sending the agreement for your review. Please let me know if you have any questions.\n\nBest regards,\n{{sender.name}}"),
    ("Payment reminder", "billing", "Payment reminder for {{company.name}}", "Hi {{contact.first_name}},\n\nA gentle reminder about the pending payment. If payment has already been made, please disregard this note.\n\nBest regards,\n{{sender.name}}"),
    ("Project progress update", "project", "Project update for {{company.name}}", "Hi {{contact.first_name}},\n\nHere is a quick update on our project. I will share the latest progress and next steps shortly.\n\nBest regards,\n{{sender.name}}"),
    ("Thank-you message", "relationship", "Thank you, {{contact.first_name}}", "Hi {{contact.first_name}},\n\nThank you for working with Rayyaan Digital Studio. We appreciate your trust and look forward to what we can build together.\n\nBest regards,\n{{sender.name}}"),
    ("Client re-engagement", "relationship", "Checking in with {{company.name}}", "Hi {{contact.first_name}},\n\nIt has been a while since we last spoke. I would love to hear how things are going at {{company.name}} and whether we can help with any upcoming work.\n\nBest regards,\n{{sender.name}}"),
]


def upgrade():
    Base.metadata.create_all(op.get_bind(), tables=TABLES)
    templates = sa.table("crm_email_templates", sa.column("name", sa.String()), sa.column("category", sa.String()), sa.column("subject", sa.String()), sa.column("body", sa.Text()), sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(templates, [{"name": name, "category": category, "subject": subject, "body": body, "created_at": now, "updated_at": now} for name, category, subject, body in TEMPLATES])


def downgrade():
    Base.metadata.drop_all(op.get_bind(), tables=list(reversed(TABLES)))
