"""Link saved Places leads to CRM records and add channel-aware templates.

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


DEFAULTS = [
    ("General Business Introduction", "outreach", "email", "Introducing Rayyaan Digital Studio to {{company.name}}", "Hello {{contact.first_name}},\n\nI came across {{company.name}} and wanted to introduce Rayyaan Digital Studio. We help businesses build professional websites and strengthen their digital presence.\n\nWould you be available for a brief conversation?\n\nBest regards,\n{{sender.company}}"),
    ("Website Development Introduction", "website", "email", "Website Development Opportunity for {{company.name}}", "Hello {{contact.first_name}},\n\nI came across {{company.name}} and wanted to introduce Rayyaan Digital Studio. We build professional websites that help customers discover and connect with businesses.\n\nWould you be open to a brief conversation about your goals?\n\nBest regards,\n{{sender.company}}"),
    ("Website Redesign Offer", "website", "email", "A fresh digital experience for {{company.name}}", "Hello {{contact.first_name}},\n\nRayyaan Digital Studio helps businesses improve the experience and performance of their websites. If a redesign is on your roadmap, I would be glad to share a few ideas for {{company.name}}.\n\nBest regards,\n{{sender.company}}"),
    ("SEO Services", "seo", "email", "Helping customers find {{company.name}} online", "Hello {{contact.first_name}},\n\nWe help businesses improve their search visibility and reach relevant customers. Would you be interested in discussing SEO opportunities for {{company.name}}?\n\nBest regards,\n{{sender.company}}"),
    ("Digital Marketing", "marketing", "email", "Digital marketing ideas for {{company.name}}", "Hello {{contact.first_name}},\n\nRayyaan Digital Studio can help {{company.name}} plan campaigns that reach the right audience. I would be happy to learn about your goals and share a few ideas.\n\nBest regards,\n{{sender.company}}"),
    ("Restaurant Website Offer", "restaurant", "email", "A digital home for {{company.name}}", "Hello {{contact.first_name}},\n\nWe build websites for hospitality businesses that can showcase menus, locations, and reservation options. Would you be interested in exploring ideas for {{company.name}}?\n\nBest regards,\n{{sender.company}}"),
    ("E-commerce Website Offer", "retail", "email", "Online sales ideas for {{company.name}}", "Hello {{contact.first_name}},\n\nRayyaan Digital Studio builds online stores designed around a business's products and customers. If online sales are part of your plans, I would love to discuss what could work for {{company.name}}.\n\nBest regards,\n{{sender.company}}"),
    ("Meeting Request", "meeting", "email", "A brief conversation with {{company.name}}", "Hello {{contact.first_name}},\n\nWould you be available for a brief conversation about {{company.name}}'s digital goals? I would be glad to work around your schedule.\n\nBest regards,\n{{sender.company}}"),
    ("Thank-you Message", "relationship", "email", "Thank you from Rayyaan Digital Studio", "Hello {{contact.first_name}},\n\nThank you for taking the time to speak with us. We appreciate the opportunity to learn about {{company.name}} and look forward to staying in touch.\n\nBest regards,\n{{sender.company}}"),
    ("Quotation Follow-up", "sales", "email", "Following up on the quotation for {{company.name}}", "Hello {{contact.first_name}},\n\nI wanted to check whether you had any questions about the quotation we shared for {{company.name}}. I would be happy to clarify the scope or next steps.\n\nBest regards,\n{{sender.company}}"),
    ("WhatsApp Business Introduction", "outreach", "whatsapp", "", "Hello {{contact.first_name}},\n\nI came across {{company.name}} and wanted to introduce Rayyaan Digital Studio. We help businesses with websites and digital marketing. Would you be interested in a brief conversation?"),
    ("WhatsApp Website Introduction", "website", "whatsapp", "", "Hello {{contact.first_name}},\n\nRayyaan Digital Studio builds professional websites for businesses. If a website is part of your plans for {{company.name}}, would you be open to a quick conversation?"),
    ("WhatsApp Follow-up", "follow-up", "whatsapp", "", "Hello {{contact.first_name}},\n\nFollowing up on my earlier message about {{company.name}}. Please let me know if a brief conversation would be useful."),
]


def upgrade():
    # Earlier revisions create tables from current ORM metadata on a fresh DB,
    # while an existing deployment has their original column sets.
    inspector = sa.inspect(op.get_bind())
    if "contact_type" not in {column["name"] for column in inspector.get_columns("crm_contacts")}:
        op.add_column("crm_contacts", sa.Column("contact_type", sa.String(20), nullable=False, server_default="person"))
    if "channel" not in {column["name"] for column in inspector.get_columns("crm_email_templates")}:
        op.add_column("crm_email_templates", sa.Column("channel", sa.String(20), nullable=False, server_default="email"))
    lead_columns = {column["name"] for column in inspector.get_columns("leads")}
    if "company_id" not in lead_columns or "contact_id" not in lead_columns:
        with op.batch_alter_table("leads") as batch:
            if "company_id" not in lead_columns:
                batch.add_column(sa.Column("company_id", sa.Integer(), nullable=True))
                batch.create_foreign_key("fk_leads_company", "crm_companies", ["company_id"], ["id"])
                batch.create_index("ix_leads_company_id", ["company_id"])
            if "contact_id" not in lead_columns:
                batch.add_column(sa.Column("contact_id", sa.Integer(), nullable=True))
                batch.create_foreign_key("fk_leads_contact", "crm_contacts", ["contact_id"], ["id"])
                batch.create_index("ix_leads_contact_id", ["contact_id"])
    op.create_index("uq_crm_business_contact_company", "crm_contacts", ["company_id"], unique=True, postgresql_where=sa.text("contact_type = 'business'"), sqlite_where=sa.text("contact_type = 'business'"))

    # Use the revision's column set, not future ORM metadata: production at
    # 0003 does not yet have the columns added in 0005 and 0006.
    lead_table = sa.table("leads", sa.column("id", sa.Integer()), sa.column("place_id", sa.String()), sa.column("company_id", sa.Integer()), sa.column("contact_id", sa.Integer()))
    company_table = sa.table("crm_companies", *[sa.column(name) for name in ("id", "name", "place_id", "website", "industry", "email", "phone", "country", "state", "city", "address", "source", "assigned_to", "stage", "tags", "notes")], sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)))
    contact_table = sa.table("crm_contacts", sa.column("id", sa.Integer()), sa.column("company_id", sa.Integer()), sa.column("contact_type", sa.String()))
    template_table = sa.table("crm_email_templates", *[sa.column(name) for name in ("name", "category", "channel", "subject", "body")], sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)))
    connection = op.get_bind()
    now = datetime.now(timezone.utc)
    for lead_id, place_id in connection.execute(sa.select(lead_table.c.id, lead_table.c.place_id)).all():
        company_id = connection.execute(sa.select(company_table.c.id).where(company_table.c.place_id == place_id)).scalar_one_or_none()
        if company_id is None:
            company_id = connection.execute(sa.insert(company_table).values(
                name="", place_id=place_id, website="", industry="", email="", phone="", country="", state="", city="", address="",
                source="Google Maps Place ID", assigned_to="", stage="New Lead", tags="", notes="", created_at=now, updated_at=now,
            ).returning(company_table.c.id)).scalar_one()
        contact_id = connection.execute(sa.select(contact_table.c.id).where(contact_table.c.company_id == company_id, contact_table.c.contact_type == "business")).scalar_one_or_none()
        if contact_id is None:
            candidates = connection.execute(sa.select(contact_table.c.id).where(contact_table.c.company_id == company_id).limit(2)).scalars().all()
            contact_id = candidates[0] if len(candidates) == 1 else None
        connection.execute(sa.update(lead_table).where(lead_table.c.id == lead_id).values(company_id=company_id, contact_id=contact_id))
    existing = set(connection.execute(sa.select(template_table.c.name)).scalars())
    for name, category, channel, subject, body in DEFAULTS:
        if name not in existing:
            connection.execute(sa.insert(template_table).values(name=name, category=category, channel=channel, subject=subject, body=body, created_at=now, updated_at=now))


def downgrade():
    op.drop_index("uq_crm_business_contact_company", table_name="crm_contacts")
    with op.batch_alter_table("leads") as batch:
        batch.drop_index("ix_leads_contact_id")
        batch.drop_index("ix_leads_company_id")
        batch.drop_constraint("fk_leads_contact", type_="foreignkey")
        batch.drop_constraint("fk_leads_company", type_="foreignkey")
        batch.drop_column("contact_id")
        batch.drop_column("company_id")
    op.drop_column("crm_email_templates", "channel")
    op.drop_column("crm_contacts", "contact_type")
