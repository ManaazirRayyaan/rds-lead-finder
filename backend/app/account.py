"""Persistent CRM account and business settings; images remain private DB blobs."""
from datetime import datetime, timezone
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .auth import authenticate, check_login_limit, clear_failed_logins, create_session_token, password_hash, record_failed_login, require_user, set_session_cookie
from .crm import _allow, actor
from .db import get_db
from .models import AccountProfile, BusinessSettings, GmailConnection

router = APIRouter(prefix="/api/crm", dependencies=[Depends(require_user)])


def profile(db: Session, username: str) -> AccountProfile:
    row = db.get(AccountProfile, username)
    if not row:
        row = AccountProfile(username=username, updated_at=datetime.now(timezone.utc))
        db.add(row)
        db.flush()
    return row


def business(db: Session) -> BusinessSettings:
    row = db.get(BusinessSettings, 1)
    if not row:
        row = BusinessSettings(id=1)
        db.add(row)
        db.flush()
    return row


class ProfilePatch(BaseModel):
    display_name: str = Field(default="", max_length=150)
    first_name: str = Field(default="", max_length=100)
    last_name: str = Field(default="", max_length=100)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str


class BusinessPatch(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=100)
    website: str = Field(default="", max_length=500)
    address: str = Field(default="", max_length=2000)
    country: str = Field(default="India", max_length=100)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    timezone: str = Field(default="Asia/Kolkata", max_length=100)
    email_signature: str = Field(default="", max_length=2000)
    quotation_branding: str = Field(default="", max_length=2000)
    proposal_branding: str = Field(default="", max_length=2000)


def _image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(422, "Use a PNG, JPEG, or WebP image.")


async def _read_image(request: Request) -> tuple[bytes, str]:
    data = await request.body()
    if not data or len(data) > 1_000_000:
        raise HTTPException(422, "Image must be between 1 byte and 1 MB.")
    mime = _image_type(data)
    if request.headers.get("content-type", "").split(";")[0] != mime:
        raise HTTPException(422, "Image content type does not match its contents.")
    return data, mime


@router.get("/settings/profile")
def get_profile(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = profile(db, user["username"])
    gmail = db.query(GmailConnection).filter_by(username=user["username"]).one_or_none()
    db.commit()
    return {"username": row.username, "role": user["role"], "display_name": row.display_name, "first_name": row.first_name, "last_name": row.last_name, "email": row.email, "email_verified": bool(gmail and gmail.email == row.email), "has_avatar": bool(row.avatar)}


@router.patch("/settings/profile")
def patch_profile(body: ProfilePatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = profile(db, user["username"])
    for key, value in body.model_dump().items():
        setattr(row, key, value.strip())
    db.commit()
    return {"saved": True}


@router.put("/settings/profile/avatar")
async def put_avatar(request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    data, mime = await _read_image(request)
    row = profile(db, user["username"])
    row.avatar, row.avatar_mime = data, mime
    db.commit()
    return {"saved": True}


@router.get("/settings/profile/avatar")
def get_avatar(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = db.get(AccountProfile, user["username"])
    if not row or not row.avatar:
        raise HTTPException(404, "No profile image.")
    return Response(row.avatar, media_type=row.avatar_mime, headers={"Cache-Control": "private, no-store"})


@router.delete("/settings/profile/avatar")
def delete_avatar(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = profile(db, user["username"])
    row.avatar, row.avatar_mime = None, ""
    db.commit()
    return {"deleted": True}


@router.post("/settings/password")
def change_password(body: PasswordChange, request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    check_login_limit(request)
    if not authenticate(user["username"], body.current_password, db):
        record_failed_login(request)
        raise HTTPException(401, "Current password is incorrect.")
    if body.new_password != body.confirm_password:
        raise HTTPException(422, "New passwords do not match.")
    if len(body.new_password) < 12 or not re.search(r"[A-Za-z]", body.new_password) or not re.search(r"\d", body.new_password) or body.new_password == body.current_password:
        raise HTTPException(422, "Use a new password of at least 12 characters with letters and numbers.")
    from .config import get_settings
    from .models import CRMUser
    if user["username"] == get_settings().admin_username.strip():
        row = profile(db, user["username"])
        row.password_hash_override = password_hash.hash(body.new_password)
    else:
        db_user = db.query(CRMUser).filter_by(username=user["username"]).one()
        db_user.password_hash = password_hash.hash(body.new_password)
        row = profile(db, user["username"])
    row.session_version += 1
    db.commit()
    clear_failed_logins(request)
    response = JSONResponse({"changed": True, "other_sessions_invalidated": True})
    set_session_cookie(response, create_session_token(user["username"], db))
    return response


@router.get("/settings/business")
def get_business(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = business(db)
    db.commit()
    return {key: getattr(row, key) for key in BusinessPatch.model_fields} | {"has_logo": bool(row.logo)}


@router.patch("/settings/business")
def patch_business(body: BusinessPatch, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = business(db)
    for key, value in body.model_dump().items():
        setattr(row, key, value.strip())
    db.commit()
    return {"saved": True}


@router.put("/settings/business/logo")
async def put_logo(request: Request, user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    data, mime = await _read_image(request)
    row = business(db)
    row.logo, row.logo_mime = data, mime
    db.commit()
    return {"saved": True}


@router.get("/settings/business/logo")
def get_logo(user: dict = Depends(actor), db: Session = Depends(get_db)):
    row = db.get(BusinessSettings, 1)
    if not row or not row.logo:
        raise HTTPException(404, "No business logo.")
    return Response(row.logo, media_type=row.logo_mime, headers={"Cache-Control": "private, no-store"})


@router.delete("/settings/business/logo")
def delete_logo(user: dict = Depends(actor), db: Session = Depends(get_db)):
    _allow(user, {"owner"})
    row = business(db)
    row.logo, row.logo_mime = None, ""
    db.commit()
    return {"deleted": True}
