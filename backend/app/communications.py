"""Gmail send-only OAuth and RDS-owned email templates/history.

Mailbox read/sync is intentionally absent until separate verified read scopes are
approved; this module never imports unrelated mailbox content.
"""
import base64
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage as MIMEEmail
from urllib.parse import urlencode

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import require_user
from .business_details import authorized_company_name, authorized_import_matches, exportable_business_details
from .config import get_settings
from .crm import _allow, _out, _visible_company, actor
from .db import get_db
from .models import AccountProfile, Activity, BusinessSettings, Company, Contact, Deal, EmailMessage, EmailTemplate, GmailConnection

router = APIRouter(prefix="/api/crm", dependencies=[Depends(require_user)])
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
OAUTH_SCOPES = f"openid email {GMAIL_SEND_SCOPE}"
VARIABLE = re.compile(r"{{\s*([a-z]+\.[a-z_]+)\s*}}")
BRACES = re.compile(r"{{|}}")
GREETING = re.compile(r"(?m)^(?:Hi|Hello)\s+{{\s*contact\.(?:first_name|full_name)\s*}}")


def _oauth_ready():
    settings = get_settings()
    if not (settings.google_oauth_client_id and settings.google_oauth_client_secret and settings.integration_encryption_key):
        raise HTTPException(503, "Gmail OAuth is not configured. Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET, and INTEGRATION_ENCRYPTION_KEY.")
    try:
        Fernet(settings.integration_encryption_key.encode())
    except (ValueError, TypeError) as exc:
        raise HTTPException(503, "INTEGRATION_ENCRYPTION_KEY is invalid.") from exc
    return settings


def _redirect_uri() -> str:
    return get_settings().public_base_url.rstrip("/") + "/api/crm/gmail/callback"


def _connection(db: Session) -> GmailConnection | None:
    return db.scalar(select(GmailConnection).where(GmailConnection.username == get_settings().admin_username.strip()))


def _visible_contact(db: Session, contact_id: int, user: dict) -> Contact:
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found.")
    if contact.company_id is not None:
        _visible_company(db, contact.company_id, user)
    elif user["role"] == "sales_executive" and contact.assigned_to != user["username"]:
        raise HTTPException(404, "Contact not found.")
    return contact


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    category: str = Field(default="outreach", max_length=80)
    channel: str = Field(default="email", pattern="^(email|whatsapp)$")
    subject: str = Field(default="", max_length=255)
    body: str = Field(min_length=1, max_length=10000)

    @model_validator(mode="after")
    def valid_subject(self):
        if self.channel == "email" and not self.subject.strip():
            raise ValueError("Email templates need a subject.")
        return self


class TemplatePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    category: str | None = Field(default=None, max_length=80)
    channel: str | None = Field(default=None, pattern="^(email|whatsapp)$")
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, min_length=1, max_length=10000)


class PreviewIn(BaseModel):
    contact_id: int | None = None
    company_id: int | None = None
    template_id: int
    deal_id: int | None = None
    service_name: str = Field(default="", max_length=150)
    meeting_date: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def valid_target(self):
        if (self.contact_id is None) == (self.company_id is None):
            raise ValueError("Select one contact or company to preview.")
        return self


class SendIn(BaseModel):
    contact_id: int
    template_id: int | None = None
    deal_id: int | None = None
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=10000)


@router.get("/gmail/status")
def gmail_status(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = _connection(db)
    settings = get_settings()
    return {"configured": bool(settings.google_oauth_client_id and settings.google_oauth_client_secret and settings.integration_encryption_key), "connected": bool(row), "email": row.email if row else None, "send_only": True, "redirect_uri": _redirect_uri(), "last_success_at": row.last_success_at if row else None, "last_error": row.last_error if row else None}


@router.get("/gmail/start")
def gmail_start(user: dict = Depends(actor)):
    _allow(user, {"owner"})
    settings = _oauth_ready()
    state = jwt.encode({"sub": user["username"], "purpose": "gmail-oauth", "exp": datetime.now(timezone.utc) + timedelta(minutes=10)}, settings.session_secret, algorithm="HS256")
    params = {"client_id": settings.google_oauth_client_id, "redirect_uri": _redirect_uri(), "response_type": "code", "scope": OAUTH_SCOPES, "access_type": "offline", "prompt": "consent", "state": state}
    return {"authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}


@router.get("/gmail/callback")
def gmail_callback(code: str = Query(default=""), state: str = Query(default=""), error: str = Query(default=""), user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    settings = _oauth_ready()
    if error:
        raise HTTPException(400, "Gmail authorization was declined.")
    try:
        payload = jwt.decode(state, settings.session_secret, algorithms=["HS256"])
    except jwt.InvalidTokenError as exc:
        raise HTTPException(400, "Invalid Gmail authorization state.") from exc
    if payload.get("purpose") != "gmail-oauth" or payload.get("sub") != user["username"] or not code:
        raise HTTPException(400, "Invalid Gmail authorization state.")
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post("https://oauth2.googleapis.com/token", data={"code": code, "client_id": settings.google_oauth_client_id, "client_secret": settings.google_oauth_client_secret, "redirect_uri": _redirect_uri(), "grant_type": "authorization_code"})
            response.raise_for_status()
            tokens = response.json()
            if not tokens.get("refresh_token") or not tokens.get("access_token") or GMAIL_SEND_SCOPE not in tokens.get("scope", ""):
                raise HTTPException(400, "Google did not grant the required offline Gmail send permission. Reconnect and approve access.")
            profile = client.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {tokens['access_token']}"})
            profile.raise_for_status()
            identity = profile.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not complete Gmail authorization with Google.") from exc
    email = identity.get("email", "")
    if not identity.get("email_verified") or not email:
        raise HTTPException(400, "Google did not return a verified account email.")
    encrypted = Fernet(settings.integration_encryption_key.encode()).encrypt(tokens["refresh_token"].encode()).decode()
    row = _connection(db)
    if row is None:
        row = GmailConnection(username=user["username"], email=email, refresh_token_encrypted=encrypted, scopes=tokens["scope"], last_success_at=datetime.now(timezone.utc))
        db.add(row)
    else:
        row.email = email
        row.refresh_token_encrypted = encrypted
        row.scopes = tokens["scope"]
        row.last_success_at = datetime.now(timezone.utc)
        row.last_error = ""
    profile = db.get(AccountProfile, user["username"])
    if not profile:
        profile = AccountProfile(username=user["username"], updated_at=datetime.now(timezone.utc))
        db.add(profile)
    profile.email = email
    db.commit()
    return RedirectResponse(settings.public_base_url.rstrip("/") + "/#communications", status_code=303)


@router.post("/gmail/disconnect")
def gmail_disconnect(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = _connection(db)
    if row:
        db.delete(row)
        db.commit()
    return {"connected": False}


@router.post("/gmail/test")
def gmail_test(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = _connection(db)
    if not row:
        raise HTTPException(503, "Connect Gmail first.")
    token = _access_token(row)
    mime = MIMEEmail()
    mime["To"] = row.email
    mime["From"] = row.email
    mime["Subject"] = "RDS CRM Gmail connection test"
    mime.set_content("This test was sent to your connected Gmail account from RDS CRM.")
    try:
        with httpx.Client(timeout=20) as client:
            response = client.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", headers={"Authorization": f"Bearer {token}"}, json={"raw": base64.urlsafe_b64encode(mime.as_bytes()).decode()})
            response.raise_for_status()
            result = response.json()
        message_id = result["id"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        row.last_error = "Gmail test email was not confirmed. Check the Gmail account before retrying."
        db.commit()
        raise HTTPException(502, row.last_error) from exc
    row.last_success_at = datetime.now(timezone.utc)
    row.last_error = ""
    db.commit()
    return {"sent_to": row.email, "provider_message_id": message_id}


@router.get("/templates")
def templates(db: Session = Depends(get_db)):
    return [_out(r) for r in db.scalars(select(EmailTemplate).order_by(EmailTemplate.category, EmailTemplate.name))]


@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = EmailTemplate(**body.model_dump())
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A template with that name already exists.")
    return _out(row)


@router.patch("/templates/{template_id}")
def update_template(template_id: int, body: TemplatePatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(EmailTemplate, template_id)
    if not row:
        raise HTTPException(404, "Template not found.")
    TemplateIn.model_validate({**_out(row), **body.model_dump(exclude_unset=True)})
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A template with that name already exists.")
    return _out(row)


@router.post("/templates/{template_id}/duplicate", status_code=201)
def duplicate_template(template_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(EmailTemplate, template_id)
    if not row:
        raise HTTPException(404, "Template not found.")
    copy = EmailTemplate(name=f"{row.name} copy {int(datetime.now(timezone.utc).timestamp())}", category=row.category, channel=row.channel, subject=row.subject, body=row.body)
    db.add(copy)
    db.commit()
    return _out(copy)


@router.delete("/templates/{template_id}")
def delete_template(template_id: int, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(EmailTemplate, template_id)
    if not row:
        raise HTTPException(404, "Template not found.")
    for message in db.scalars(select(EmailMessage).where(EmailMessage.template_id == template_id)):
        message.template_id = None
    db.delete(row)
    db.commit()
    return {"deleted": 1}


def render_template(db: Session, user: dict, body: PreviewIn):
    template = db.get(EmailTemplate, body.template_id)
    if not template:
        raise HTTPException(404, "Template not found.")
    contact = _visible_contact(db, body.contact_id, user) if body.contact_id else None
    company = db.get(Company, contact.company_id) if contact and contact.company_id else _visible_company(db, body.company_id, user) if body.company_id else None
    deal = db.get(Deal, body.deal_id) if body.deal_id else None
    if deal and (deal.company_id != (company.id if company else None) or (contact and deal.contact_id not in {None, contact.id})):
        raise HTTPException(422, "Deal does not match this contact.")
    imported = None
    if company:
        by_company, by_place = authorized_import_matches(
            db, {company.id}, {company.place_id} if company.place_id else set())
        imported = by_company.get(company.id) or by_place.get(company.place_id)
    permitted_import = imported if imported and imported[1].outreach_permitted else None
    company_name = authorized_company_name(company) or (permitted_import[0].name if permitted_import else "")
    company_details = exportable_business_details(company, *(permitted_import or (None, None)))
    person_name = " ".join(filter(None, [contact.first_name.strip(), contact.last_name.strip()])) if contact else ""
    greeting = f"Hello {company_name} Team" if company_name else "Hello"
    sender_profile = db.get(AccountProfile, user["username"])
    sender_business = db.get(BusinessSettings, 1)
    values = {
        "contact.first_name": contact.first_name.strip() if contact and contact.first_name.strip() else (f"{company_name} Team" if company_name else "there"),
        "contact.last_name": contact.last_name.strip() if contact else "",
        "contact.full_name": person_name or (f"{company_name} Team" if company_name else "there"),
        "company.name": company_name or "your business",
        "company.website": company_details["website"]["value"] or "",
        "company.industry": company_details["industry"]["value"] or "",
        "company.city": company_details["city"]["value"] or "",
        "service.name": body.service_name or (deal.service if deal else "") or "digital services", "deal.name": deal.title if deal else "",
        "sender.name": (sender_profile.display_name or sender_profile.first_name or user["username"]) if sender_profile else user["username"],
        "sender.company": sender_business.name if sender_business else "Rayyaan Digital Studio",
        "sender.email": sender_business.email if sender_business else "",
        "sender.phone": sender_business.phone if sender_business else "",
        "sender.website": sender_business.website if sender_business else "",
        "sender.signature": sender_business.email_signature if sender_business else "",
        "meeting.date": body.meeting_date,
    }
    source_body = template.body if person_name else GREETING.sub(greeting, template.body)
    missing = sorted({match.group(1) for source in (template.subject, source_body) for match in VARIABLE.finditer(source) if match.group(1) not in values or (not values[match.group(1)] and match.group(1) != "contact.last_name")})
    if missing:
        raise HTTPException(422, f"Fill these template variables before sending: {', '.join(missing)}")
    subject = VARIABLE.sub(lambda m: values[m.group(1)], template.subject)
    text = VARIABLE.sub(lambda m: values[m.group(1)], source_body)
    if BRACES.search(subject) or BRACES.search(text):
        raise HTTPException(422, "Template contains an unknown or unresolved placeholder.")
    return {"subject": subject, "body": text, "recipient": contact.email if contact and template.channel == "email" else (contact.whatsapp or contact.phone) if contact else "", "template_id": template.id, "channel": template.channel}


@router.post("/templates/preview")
def preview(body: PreviewIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    return render_template(db, user, body)


def _access_token(connection: GmailConnection) -> str:
    settings = _oauth_ready()
    try:
        refresh_token = Fernet(settings.integration_encryption_key.encode()).decrypt(connection.refresh_token_encrypted.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(503, "Gmail token cannot be decrypted. Reconnect the account.") from exc
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post("https://oauth2.googleapis.com/token", data={"client_id": settings.google_oauth_client_id, "client_secret": settings.google_oauth_client_secret, "refresh_token": refresh_token, "grant_type": "refresh_token"})
            response.raise_for_status()
            return response.json()["access_token"]
    except (httpx.HTTPError, KeyError) as exc:
        raise HTTPException(502, "Gmail authorization could not be refreshed. Reconnect the account.") from exc


@router.get("/emails")
def emails(contact_id: int | None = None, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    stmt = select(EmailMessage)
    if contact_id is not None:
        _visible_contact(db, contact_id, user)
        stmt = stmt.where(EmailMessage.contact_id == contact_id)
    elif user["role"] == "sales_executive":
        visible_ids = select(Company.id).where(Company.assigned_to == user["username"])
        own_contacts = select(Contact.id).where(Contact.company_id.is_(None), Contact.assigned_to == user["username"])
        stmt = stmt.where(or_(EmailMessage.company_id.in_(visible_ids), EmailMessage.contact_id.in_(own_contacts)))
    return [_out(r) for r in db.scalars(stmt.order_by(EmailMessage.sent_at.desc()).limit(200))]


@router.post("/emails/send", status_code=201)
def send_email(body: SendIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    contact = _visible_contact(db, body.contact_id, user)
    if not contact.consent:
        raise HTTPException(422, "Outreach consent is not recorded for this contact.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact.email):
        raise HTTPException(422, "Contact needs a valid email address.")
    if "\r" in body.subject or "\n" in body.subject:
        raise HTTPException(422, "Email subject must be one line.")
    if BRACES.search(body.subject) or BRACES.search(body.body):
        raise HTTPException(422, "Resolve all template variables before sending.")
    if body.deal_id:
        deal = db.get(Deal, body.deal_id)
        if not deal or deal.company_id != contact.company_id:
            raise HTTPException(422, "Deal does not match this contact.")
    if body.template_id and not db.get(EmailTemplate, body.template_id):
        raise HTTPException(422, "Template not found.")
    if body.template_id and db.get(EmailTemplate, body.template_id).channel != "email":
        raise HTTPException(422, "Select an email template to send through Gmail.")
    connection = _connection(db)
    if not connection:
        raise HTTPException(503, "Gmail is not connected. Connect it in Communications first.")
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    recent = db.scalar(select(func.count(EmailMessage.id)).where(EmailMessage.sent_at >= since, EmailMessage.status.in_(["pending", "sent"]))) or 0
    if recent >= 20:
        raise HTTPException(429, "RDS CRM limits sending to 20 messages per hour.")
    message = EmailMessage(contact_id=contact.id, company_id=contact.company_id, deal_id=body.deal_id, template_id=body.template_id, sender=connection.email, recipient=contact.email, subject=body.subject, body=body.body, status="pending")
    db.add(message)
    db.commit()
    try:
        token = _access_token(connection)
        mime = MIMEEmail()
        mime["To"] = contact.email
        mime["From"] = connection.email
        mime["Subject"] = body.subject
        mime.set_content(body.body)
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
        with httpx.Client(timeout=20) as client:
            response = client.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", headers={"Authorization": f"Bearer {token}"}, json={"raw": raw})
            response.raise_for_status()
            result = response.json()
        message.provider_message_id = result["id"]
        message.provider_thread_id = result.get("threadId", "")
        message.status = "sent"
        connection.last_success_at = datetime.now(timezone.utc)
        connection.last_error = ""
        db.add(Activity(actor=user["username"], action="email.sent", detail=body.subject, company_id=contact.company_id, contact_id=contact.id, deal_id=body.deal_id))
        db.commit()
    except (httpx.HTTPError, KeyError) as exc:
        message.status = "unknown" if isinstance(exc, (httpx.TimeoutException, KeyError)) else "failed"
        connection.last_error = "Gmail send was not confirmed. Check message history before retrying."
        db.commit()
        raise HTTPException(502, "Gmail did not confirm sending. Check message status before retrying.") from exc
    except HTTPException:
        message.status = "failed"
        db.commit()
        raise
    return _out(message)
