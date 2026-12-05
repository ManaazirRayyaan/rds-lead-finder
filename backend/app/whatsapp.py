"""Official WhatsApp Cloud API, restricted to documented opt-in and approved templates."""
import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Literal

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from .config import get_settings
from .crm import _allow, _out, actor
from .communications import _visible_contact
from .db import get_db
from .models import Activity, AutomationSettings, Company, CRMTask, Contact, WhatsAppIntegration, WhatsAppMessage, WhatsAppWebhookEvent

router = APIRouter(prefix="/api/crm/whatsapp")


def _cipher() -> Fernet:
    try:
        return Fernet(get_settings().integration_encryption_key.encode())
    except (ValueError, TypeError) as exc:
        raise HTTPException(503, "Set a valid INTEGRATION_ENCRYPTION_KEY before configuring WhatsApp.") from exc


def _secret(value: str) -> str:
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(503, "Stored WhatsApp credentials cannot be decrypted. Reconfigure the integration.") from exc


def _config(db: Session) -> WhatsAppIntegration | None:
    return db.get(WhatsAppIntegration, 1)


def _switches(db: Session) -> AutomationSettings:
    row = db.get(AutomationSettings, 1)
    if not row:
        row = AutomationSettings(id=1, emergency_stop=True, production_sending_enabled=False)
        db.add(row)
        db.flush()
    return row


def _phone(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def _contact_for_phone(db: Session, phone: str) -> Contact | None:
    # Deliberately scan only contacts with a WhatsApp number. Ambiguous matches
    # remain unmatched; a mobile number is not proof of the correct CRM company.
    matches = [c for c in db.scalars(select(Contact).where(or_(Contact.whatsapp != "", Contact.phone != ""))) if phone and phone in {_phone(c.whatsapp), _phone(c.phone)}]
    return matches[0] if len(matches) == 1 else None


class ConfigureIn(BaseModel):
    meta_business_id: str = Field(default="", max_length=100)
    waba_id: str = Field(min_length=1, max_length=100)
    phone_number_id: str = Field(min_length=1, max_length=100)
    access_token: str = Field(min_length=10)
    app_secret: str = Field(min_length=10)
    graph_version: str = Field(default="v27.0", pattern=r"^v\d+\.0$")


class SendTemplateIn(BaseModel):
    contact_id: int
    client_request_id: str = Field(min_length=16, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    template_name: str = Field(pattern=r"^[a-z0-9_]{1,150}$")
    language: str = Field(default="en_US", pattern=r"^[a-z]{2,3}(?:_[A-Z]{2})?$")
    body_parameters: list[str] = Field(default_factory=list, max_length=10)
    purpose: Literal["general", "proposal"] = "general"


class SwitchesIn(BaseModel):
    emergency_stop: bool
    production_sending_enabled: bool


class ClassificationIn(BaseModel):
    classification: str = Field(pattern="^(interested|not_interested|requesting_pricing|requesting_meeting|needs_information|opted_out|unclear)$")


class AssociateIn(BaseModel):
    contact_id: int


@router.get("/status")
def status(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = _config(db)
    switches = _switches(db)
    db.commit()
    return {"configured": bool(row), "meta_business_id": row.meta_business_id if row else "", "waba_id": row.waba_id if row else "", "phone_number_id": row.phone_number_id if row else "", "graph_version": row.graph_version if row else "v27.0", "access_token_masked": "••••••••" if row else "", "app_secret_masked": "••••••••" if row else "", "webhook_url": get_settings().public_base_url.rstrip("/") + "/api/crm/whatsapp/webhook", "last_success_at": row.last_success_at if row else None, "last_error": row.last_error if row else None, "emergency_stop": switches.emergency_stop, "production_sending_enabled": switches.production_sending_enabled}


@router.post("/configure")
def configure(body: ConfigureIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    cipher = _cipher()
    row = _config(db)
    if not row:
        row = WhatsAppIntegration(id=1, verify_token_encrypted=cipher.encrypt(token_urlsafe(32).encode()).decode())
        db.add(row)
    row.meta_business_id = body.meta_business_id.strip()
    row.waba_id = body.waba_id.strip()
    row.phone_number_id = body.phone_number_id.strip()
    row.graph_version = body.graph_version
    row.access_token_encrypted = cipher.encrypt(body.access_token.strip().encode()).decode()
    row.app_secret_encrypted = cipher.encrypt(body.app_secret.strip().encode()).decode()
    row.last_success_at = None
    row.last_error = ""
    db.commit()
    return {"configured": True, "webhook_verify_token": _secret(row.verify_token_encrypted)}


@router.post("/rotate-verification-token")
def rotate_token(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = _config(db)
    if not row:
        raise HTTPException(404, "Configure WhatsApp first.")
    token = token_urlsafe(32)
    row.verify_token_encrypted = _cipher().encrypt(token.encode()).decode()
    db.commit()
    return {"webhook_verify_token": token}


@router.post("/disconnect")
def disconnect(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = _config(db)
    if row:
        db.delete(row)
    switches = _switches(db)
    switches.emergency_stop = True
    switches.production_sending_enabled = False
    db.commit()
    return {"configured": False}


@router.patch("/sending-controls")
def sending_controls(body: SwitchesIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    config = _config(db)
    if body.production_sending_enabled and (not config or not config.last_success_at):
        raise HTTPException(422, "Configure and successfully test WhatsApp before enabling provider sending.")
    row = _switches(db)
    row.emergency_stop = body.emergency_stop
    row.production_sending_enabled = body.production_sending_enabled
    db.commit()
    return {"emergency_stop": row.emergency_stop, "production_sending_enabled": row.production_sending_enabled}


@router.post("/test")
def test_connection(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = _config(db)
    if not row:
        raise HTTPException(503, "Configure WhatsApp first.")
    try:
        with httpx.Client(timeout=15) as client:
            response = client.get(f"https://graph.facebook.com/{row.graph_version}/{row.phone_number_id}", params={"fields": "display_phone_number,verified_name"}, headers={"Authorization": f"Bearer {_secret(row.access_token_encrypted)}"})
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        row.last_error = "Meta connection test failed. Check IDs, token, and permissions."
        db.commit()
        raise HTTPException(502, row.last_error) from exc
    row.last_success_at = datetime.now(timezone.utc)
    row.last_error = ""
    db.commit()
    return {"connected": True, "display_phone_number": result.get("display_phone_number"), "verified_name": result.get("verified_name")}


@router.get("/templates")
def approved_templates(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = _config(db)
    if not row:
        raise HTTPException(503, "Configure WhatsApp first.")
    try:
        with httpx.Client(timeout=15) as client:
            response = client.get(f"https://graph.facebook.com/{row.graph_version}/{row.waba_id}/message_templates", params={"fields": "name,language,status,category,components", "limit": 100}, headers={"Authorization": f"Bearer {_secret(row.access_token_encrypted)}"})
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Could not load approved Meta templates.") from exc
    return [{"name": t.get("name"), "language": t.get("language"), "category": t.get("category"), "components": t.get("components", [])} for t in result.get("data", []) if t.get("status") == "APPROVED"]


@router.post("/send-template", status_code=201)
def send_template(body: SendTemplateIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    previous = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.client_request_id == body.client_request_id))
    if previous:
        if previous.contact_id != body.contact_id or previous.template_name != body.template_name or previous.purpose != body.purpose:
            raise HTTPException(409, "This request ID was already used for another message.")
        return _out(previous)
    config = _config(db)
    controls = _switches(db)
    if not config or controls.emergency_stop or not controls.production_sending_enabled:
        raise HTTPException(503, "WhatsApp provider sending is disabled. The owner must configure and explicitly enable it.")
    contact = _visible_contact(db, body.contact_id, user)
    if not contact.whatsapp_consent or contact.whatsapp_opted_out or not all((contact.whatsapp_consent_at, contact.whatsapp_consent_source.strip(), contact.whatsapp_consent_scope.strip(), contact.whatsapp_consent_evidence.strip())):
        raise HTTPException(422, "Document date, source, scope, and evidence of WhatsApp opt-in; opted-out contacts cannot be sent to.")
    consent_at = contact.whatsapp_consent_at
    if (consent_at if consent_at.tzinfo else consent_at.replace(tzinfo=timezone.utc)) > datetime.now(timezone.utc):
        raise HTTPException(422, "WhatsApp opt-in date cannot be in the future.")
    phone = _phone(contact.whatsapp or contact.phone)
    if not 8 <= len(phone) <= 15:
        raise HTTPException(422, "Contact needs an international WhatsApp number.")
    if any(not p.strip() or len(p) > 1000 for p in body.body_parameters):
        raise HTTPException(422, "Template parameters must be non-empty and at most 1000 characters.")
    approved = next((t for t in approved_templates(user, db) if t["name"] == body.template_name and t["language"] == body.language), None)
    if not approved:
        raise HTTPException(422, "This template is not currently approved in Meta.")
    category = (approved.get("category") or "").lower()
    allowed_scope = {part.strip().lower() for part in contact.whatsapp_consent_scope.split(",")}
    if category not in {"marketing", "utility", "authentication"} or category not in allowed_scope:
        raise HTTPException(422, "This contact's documented opt-in scope does not cover the Meta template category.")
    if any(c.get("type") in {"HEADER", "BUTTONS"} and re.search(r"{{\d+}}", c.get("text", "")) for c in approved["components"]):
        raise HTTPException(422, "Templates with dynamic header or button variables are not supported yet.")
    body_component = next((c for c in approved["components"] if c.get("type") == "BODY"), {})
    expected_parameters = max([int(n) for n in re.findall(r"{{(\d+)}}", body_component.get("text", ""))] or [0])
    if len(body.body_parameters) != expected_parameters:
        raise HTTPException(422, f"This Meta template requires {expected_parameters} body parameter(s).")
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    if (db.scalar(select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.direction == "outbound", WhatsAppMessage.created_at >= since)) or 0) >= 25:
        raise HTTPException(429, "RDS CRM limits WhatsApp sending to 25 messages per day.")
    message = WhatsAppMessage(client_request_id=body.client_request_id, contact_id=contact.id, company_id=contact.company_id, phone=phone, direction="outbound", message_type="template", template_name=body.template_name, purpose=body.purpose, body=" | ".join(body.body_parameters), status="pending")
    db.add(message)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This message request was already submitted. Refresh history before retrying.") from exc
    template = {"name": body.template_name, "language": {"code": body.language}}
    if body.body_parameters:
        template["components"] = [{"type": "body", "parameters": [{"type": "text", "text": value} for value in body.body_parameters]}]
    try:
        with httpx.Client(timeout=20) as client:
            response = client.post(f"https://graph.facebook.com/{config.graph_version}/{config.phone_number_id}/messages", headers={"Authorization": f"Bearer {_secret(config.access_token_encrypted)}"}, json={"messaging_product": "whatsapp", "to": phone, "type": "template", "template": template})
            response.raise_for_status()
            result = response.json()
        message.provider_message_id = result["messages"][0]["id"]
        message.status = "submitted"
        config.last_success_at = datetime.now(timezone.utc)
        config.last_error = ""
        db.add(Activity(actor=user["username"], action="whatsapp.submitted", detail=body.template_name, company_id=contact.company_id, contact_id=contact.id))
        db.commit()
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        message.status = "unknown" if isinstance(exc, (httpx.TimeoutException, KeyError, IndexError)) else "failed"
        config.last_error = "Meta did not confirm the message. Check provider status before retrying."
        db.commit()
        raise HTTPException(502, config.last_error) from exc
    return _out(message)


@router.get("/messages")
def messages(contact_id: int | None = None, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    stmt = select(WhatsAppMessage)
    if contact_id is not None:
        _visible_contact(db, contact_id, user)
        stmt = stmt.where(WhatsAppMessage.contact_id == contact_id)
    elif user["role"] == "sales_executive":
        # Unmatched messages may include another team's client; only managers see them.
        visible_companies = select(Company.id).where(Company.assigned_to == user["username"])
        ids = select(Contact.id).where(or_(Contact.company_id.in_(visible_companies), and_(Contact.company_id.is_(None), Contact.assigned_to == user["username"])))
        stmt = stmt.where(WhatsAppMessage.contact_id.in_(ids))
    return [_out(m) for m in db.scalars(stmt.order_by(WhatsAppMessage.created_at.desc()).limit(200))]


@router.patch("/messages/{message_id}/classification")
def correct_classification(message_id: int, body: ClassificationIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager", "sales_executive"})
    row = db.get(WhatsAppMessage, message_id)
    if not row or row.direction != "inbound":
        raise HTTPException(404, "Inbound message not found.")
    if row.contact_id:
        _visible_contact(db, row.contact_id, user)
    elif user["role"] == "sales_executive":
        raise HTTPException(403, "Only a manager may review unmatched conversations.")
    row.classification = body.classification
    if row.contact_id and body.classification == "opted_out":
        contact = db.get(Contact, row.contact_id)
        contact.whatsapp_opted_out = True
        contact.whatsapp_consent = False
    db.commit()
    return _out(row)


@router.post("/messages/{message_id}/associate")
def associate_message(message_id: int, body: AssociateIn, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner", "sales_manager"})
    row = db.get(WhatsAppMessage, message_id)
    contact = db.get(Contact, body.contact_id)
    if not row or row.direction != "inbound" or row.contact_id or not contact:
        raise HTTPException(404, "Unmatched message or contact not found.")
    if row.phone not in {_phone(contact.whatsapp), _phone(contact.phone)}:
        raise HTTPException(422, "Contact phone does not match the inbound sender.")
    row.contact_id = contact.id
    row.company_id = contact.company_id
    if row.classification == "opted_out":
        contact.whatsapp_opted_out = True
        contact.whatsapp_consent = False
    db.add(CRMTask(title="Review matched WhatsApp reply", company_id=contact.company_id, contact_id=contact.id, assigned_to=contact.assigned_to, priority="high", notes="Conversation manually matched; review before responding."))
    db.add(Activity(actor=user["username"], action="whatsapp.associated", detail=f"Message {row.id} matched after manual review", company_id=contact.company_id, contact_id=contact.id))
    db.commit()
    return _out(row)


@router.get("/webhook", response_class=PlainTextResponse)
def verify_webhook(mode: str = Query(alias="hub.mode", default=""), token: str = Query(alias="hub.verify_token", default=""), challenge: str = Query(alias="hub.challenge", default=""), db: Session = Depends(get_db)):
    row = _config(db)
    if mode != "subscribe" or not row or not token or not hmac.compare_digest(token, _secret(row.verify_token_encrypted)):
        raise HTTPException(403, "Webhook verification failed.")
    return challenge


def _classify(text: str) -> str:
    value = text.strip().lower()
    if value in {"stop", "unsubscribe", "opt out", "cancel", "remove me"}:
        return "opted_out"
    if any(word in value for word in ("price", "pricing", "quote", "cost")):
        return "requesting_pricing"
    if any(word in value for word in ("meeting", "call", "schedule")):
        return "requesting_meeting"
    return "unclear"


@router.post("/webhook")
async def receive_webhook(request: Request, x_hub_signature_256: str = Header(default=""), db: Session = Depends(get_db)):
    row = _config(db)
    if not row:
        raise HTTPException(503, "WhatsApp webhook is not configured.")
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(413, "Webhook payload too large.")
    expected = "sha256=" + hmac.new(_secret(row.app_secret_encrypted).encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(x_hub_signature_256, expected):
        raise HTTPException(403, "Invalid Meta webhook signature.")
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "Invalid webhook JSON.") from exc
    if payload.get("object") != "whatsapp_business_account":
        raise HTTPException(400, "Unexpected webhook object.")
    count = 0
    seen_events = set()
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if value.get("metadata", {}).get("phone_number_id") != row.phone_number_id:
                continue
            for incoming in value.get("messages", []):
                message_id = incoming.get("id", "")
                event_key = "message:" + message_id
                if not message_id or event_key in seen_events or db.get(WhatsAppWebhookEvent, event_key):
                    continue
                seen_events.add(event_key)
                phone = _phone(incoming.get("from", ""))
                contact = _contact_for_phone(db, phone)
                text = incoming.get("text", {}).get("body", "") if incoming.get("type") == "text" else ""
                classification = _classify(text)
                db.add(WhatsAppWebhookEvent(event_key=event_key))
                db.add(WhatsAppMessage(provider_message_id=message_id, contact_id=contact.id if contact else None, company_id=contact.company_id if contact else None, phone=phone, direction="inbound", message_type=incoming.get("type", "unknown")[:30], body=text[:10000], status="received", classification=classification))
                if contact:
                    if classification == "opted_out":
                        contact.whatsapp_opted_out = True
                        contact.whatsapp_consent = False
                    db.add(CRMTask(title="Review WhatsApp reply" if classification != "requesting_pricing" else "Prepare verified pricing response", company_id=contact.company_id, contact_id=contact.id, assigned_to=contact.assigned_to, priority="high", notes="Inbound WhatsApp reply; classification is a suggestion, not a confirmed decision."))
                    db.add(Activity(actor="whatsapp-webhook", action="whatsapp.received", detail=classification, company_id=contact.company_id, contact_id=contact.id))
                count += 1
            for update in value.get("statuses", []):
                message_id = update.get("id", "")
                status = update.get("status", "")
                if status not in {"sent", "delivered", "read", "failed"}:
                    continue
                event_key = f"status:{message_id}:{status}:{update.get('timestamp', '')}"
                if not message_id or event_key in seen_events or db.get(WhatsAppWebhookEvent, event_key):
                    continue
                seen_events.add(event_key)
                db.add(WhatsAppWebhookEvent(event_key=event_key))
                message = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.provider_message_id == message_id))
                if message and message.direction == "outbound":
                    order = {"pending": 0, "submitted": 1, "sent": 2, "delivered": 3, "read": 4}
                    if status == "failed" or order.get(status, 0) >= order.get(message.status, 0):
                        message.status = status
                        message.status_at = datetime.now(timezone.utc)
                count += 1
    db.commit()
    return {"processed": count}
