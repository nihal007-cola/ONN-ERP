from datetime import datetime, timedelta, timezone
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from jose import jwt, JWTError
from pydantic import BaseModel, EmailStr, Field
import redis
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.email import send_html_email
from app.db.session import get_db
from app.models.core import Tenant, User
from app.security.auth import (
    create_access_token,
    create_refresh_token,
    get_current_user,
    hash_password,
    require_superadmin,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

OTP_TTL_SECONDS = 600
OTP_MAX_ATTEMPTS = 5
RESET_TOKEN_MINUTES = 15


def _get_redis() -> redis.Redis:
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def _make_action_token(user_id: str, action: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=48)
    return jwt.encode({"sub": user_id, "act": action, "exp": exp}, settings.secret_key, algorithm="HS256")


def _make_reset_token(user_id: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=RESET_TOKEN_MINUTES)
    return jwt.encode({"sub": user_id, "act": "password_reset", "exp": exp}, settings.secret_key, algorithm="HS256")


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    tenant_id: UUID


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ApproveRequest(BaseModel):
    role: str = Field(default="operator", pattern="^(superadmin|tenant_admin|operator|viewer)$")
    tenant_id: UUID | None = None


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    business_slug: str | None = None


class VerifyOtpRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6, pattern="^[0-9]{6}$")


class ResetPasswordRequest(BaseModel):
    reset_token: str = Field(min_length=10)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    status: str
    tenant_id: UUID | None

    model_config = {"from_attributes": True}


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email already registered")
    tenant = db.get(Tenant, payload.tenant_id)
    if not tenant or not tenant.is_active or tenant.status != "approved":
        raise HTTPException(status_code=400, detail="Selected business/tenant is not active or approved")

    is_bootstrap_admin = (
        email == settings.admin_email.lower().strip()
        and db.scalar(select(User).where(User.role == "superadmin")) is None
    )

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        tenant_id=tenant.id,
        password_hash=hash_password(payload.password),
        role="superadmin" if is_bootstrap_admin else "operator",
        status="approved" if is_bootstrap_admin else "pending",
        approved_at=datetime.now(timezone.utc) if is_bootstrap_admin else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    if user.status == "pending":
        base = str(request.base_url).rstrip("/")
        app_url = f"{base}/api/v1/auth/email-action?token={_make_action_token(str(user.id), 'approve')}"
        rej_url = f"{base}/api/v1/auth/email-action?token={_make_action_token(str(user.id), 'reject')}"
        html = f"""<h3>New ONNerp Access Request</h3>
        <p><b>{user.full_name}</b> ({user.email}) requested access.</p>
        <p><a href="{app_url}" style="padding:10px 18px;background:#2563eb;color:#fff;text-decoration:none;border-radius:6px;">Approve</a>
        &nbsp; <a href="{rej_url}" style="padding:10px 18px;background:#dc2626;color:#fff;text-decoration:none;border-radius:6px;">Reject</a></p>"""
        txt = f"New request: {user.full_name} ({user.email})\nApprove: {app_url}\nReject: {rej_url}"
        send_html_email(settings.admin_email, f"ONNerp Access Request: {user.full_name}", html, txt)
    return user


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if user.status != "approved":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Account is {user.status}; awaiting admin approval")

    return {
        "access_token": create_access_token(user),
        "refresh_token": create_refresh_token(user),
        "token_type": "bearer",
        "user": UserOut.model_validate(user),
    }


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    user = db.scalar(select(User).where(User.email == email))
    if user and user.status == "approved":
        otp = f"{secrets.randbelow(1_000_000):06d}"
        r = _get_redis()
        r.setex(f"pwd_otp:{email}", OTP_TTL_SECONDS, otp)
        r.setex(f"pwd_otp_attempts:{email}", OTP_TTL_SECONDS, "0")
        html = f"""<h3>ONNerp Password Reset OTP</h3>
        <p>Your 6-digit password reset code is:</p>
        <p style="font-size:24px;font-weight:bold;letter-spacing:4px;">{otp}</p>
        <p>This code expires in 10 minutes.</p>"""
        txt = f"Your ONNerp password reset OTP is {otp}. It expires in 10 minutes."
        send_html_email(user.email, "ONNerp Password Reset OTP", html, txt)
    return {"message": "If an approved account exists for that email, an OTP has been sent."}


@router.post("/verify-otp")
def verify_otp(payload: VerifyOtpRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    r = _get_redis()
    otp_key = f"pwd_otp:{email}"
    att_key = f"pwd_otp_attempts:{email}"
    stored_otp = r.get(otp_key)
    if not stored_otp:
        raise HTTPException(status_code=400, detail="OTP expired or invalid")

    attempts = int(r.get(att_key) or "0")
    if attempts >= OTP_MAX_ATTEMPTS:
        r.delete(otp_key, att_key)
        raise HTTPException(status_code=429, detail="Too many OTP attempts; request a new code")

    if not secrets.compare_digest(stored_otp, payload.otp):
        r.setex(att_key, OTP_TTL_SECONDS, str(attempts + 1))
        raise HTTPException(status_code=400, detail="Invalid OTP")

    user = db.scalar(select(User).where(User.email == email))
    if not user or user.status != "approved":
        raise HTTPException(status_code=400, detail="Invalid OTP")

    r.delete(otp_key, att_key)
    return {"reset_token": _make_reset_token(str(user.id)), "expires_in_minutes": RESET_TOKEN_MINUTES}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    try:
        data = jwt.decode(payload.reset_token, settings.secret_key, algorithms=["HS256"])
        if data.get("act") != "password_reset":
            raise HTTPException(status_code=400, detail="Invalid reset token")
        user_id = UUID(data["sub"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user = db.get(User, user_id)
    if not user or user.status != "approved":
        raise HTTPException(status_code=404, detail="User not found")

    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"message": "Password updated successfully"}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.get("/pending", response_model=list[UserOut])
def list_pending(_: User = Depends(require_superadmin), db: Session = Depends(get_db)):
    return list(db.scalars(select(User).where(User.status == "pending")).all())


@router.post("/approve/{user_id}", response_model=UserOut)
def approve_user(
    user_id: UUID,
    payload: ApproveRequest,
    _: User = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    target_tenant_id = payload.tenant_id or user.tenant_id
    if not target_tenant_id:
        raise HTTPException(status_code=400, detail="tenant_id is required to approve a user")
    tenant = db.get(Tenant, target_tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    tenant_user_count = db.scalar(select(func.count(User.id)).where(User.tenant_id == tenant.id, User.id != user.id)) or 0
    if tenant_user_count >= tenant.max_users:
        raise HTTPException(status_code=400, detail=f"Tenant user limit ({tenant.max_users}) reached")

    user.status = "approved"
    user.role = payload.role
    user.tenant_id = tenant.id
    user.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return user


@router.get("/email-action", response_class=HTMLResponse)
def email_action(token: str, db: Session = Depends(get_db)):
    try:
        data = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        uid, act = UUID(data["sub"]), data["act"]
    except (JWTError, KeyError, ValueError):
        return HTMLResponse("<h2>Invalid or expired approval link.</h2>", status_code=400)
    user = db.get(User, uid)
    if not user:
        return HTMLResponse("<h2>User not found.</h2>", status_code=404)
    if act == "approve":
        user.status = "approved"
        user.approved_at = datetime.now(timezone.utc)
        msg = f"Approved {user.full_name} ({user.email}). They can now sign in."
    elif act == "reject":
        user.status = "rejected"
        msg = f"Rejected {user.full_name} ({user.email})."
    else:
        return HTMLResponse("<h2>Unknown action.</h2>", status_code=400)
    db.commit()
    return HTMLResponse(f"<html><body style='font-family:sans-serif;padding:40px;background:#0f172a;color:#fff;'><h2>ONNerp</h2><p>{msg}</p></body></html>")
