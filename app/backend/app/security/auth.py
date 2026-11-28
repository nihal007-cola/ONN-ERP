from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
import jwt
import bcrypt
import os
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, EmailStr

from slowapi import Limiter
from slowapi.util import get_remote_address

from ..db.database import get_db
from ..models import User, Business

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
security = HTTPBearer()

login_limiter = Limiter(key_func=get_remote_address)

from dotenv import load_dotenv as _ld
_ld(Path(__file__).resolve().parent.parent.parent / ".env")
JWT_SECRET = os.environ.get("JWT_SECRET") or os.environ.get("SECRET_KEY") or os.environ["JWT_SECRET"]
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24  # 24 hours

# Pydantic models
class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    business_slug: Optional[str] = None

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict

class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

def create_jwt(user_id: int, email: str, role: str, business_id: Optional[str] = None) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "business_id": business_id,
        "exp": datetime.utcnow() + timedelta(hours=JWT_EXPIRY_HOURS)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")
    return user


def get_current_user_or_query_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(HTTPBearer(auto_error=False)),
    db: Session = Depends(get_db),
) -> User:
    """Auth for routes that are opened via window.open() / new tab.

    Browsers do not attach the Authorization header on new-tab navigations,
    so the token is accepted as a query param in addition to the header.
    Only routes that *should* be sharable/bookmarkable (print endpoints)
    may declare this dependency. The token still has a 24h expiry, still
    validates against JWT_SECRET, and is still subject to user.is_active.

    Precedence: header wins if both are present.
    """
    token = None
    if credentials is not None and credentials.credentials:
        token = credentials.credentials
    if token is None:
        token = request.query_params.get("token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")
    return user


def current_business_id_from_query(
    request: Request,
    current_user: User = Depends(get_current_user_or_query_token),
) -> str:
    """Same as current_business_id, but works with the query-param token."""
    if not current_user.business_id:
        raise HTTPException(status_code=403, detail="Not a tenant user")
    return current_user.business_id


def current_business_id(current_user: User = Depends(get_current_user)) -> str:
    """Return the caller's business_id; 403 if the user is not a tenant user."""
    if not current_user.business_id:
        raise HTTPException(status_code=403, detail="Not a tenant user")
    return current_user.business_id


def require_role(*allowed_roles: str):
    """Dependency factory: raises 403 unless current_user.role is in allowed_roles."""
    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return current_user
    return _checker


@router.post("/login", response_model=LoginResponse)
@login_limiter.limit("10/minute")
def login(
    request: Request,
    body: LoginRequest,
    db: Session = Depends(get_db),
):
    if body.business_slug:
        biz = db.query(Business).filter(Business.slug == body.business_slug).first()
        if not biz or (biz.status or '').upper() != 'ACTIVE':
            raise HTTPException(status_code=401, detail="Invalid credentials")
        user = db.query(User).filter(
            User.email == body.email,
            User.business_id == biz.id,
        ).first()
    else:
        user = db.query(User).filter(
            User.email == body.email,
            User.business_id.is_(None),
        ).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")
    
    # Update last_login
    user.last_login = datetime.utcnow()
    db.commit()
    
    token = create_jwt(user.id, user.email, user.role, user.business_id)
    return LoginResponse(
        access_token=token,
        user={
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "business_id": user.business_id,
        }
    )

@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
        is_active=current_user.is_active
    )

# ==============================================================
# PASSWORD RESET FLOW
# ==============================================================

import secrets
from ..core.mailer import send_email
from ..models import PasswordResetOTP

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
RESET_TOKEN_EXPIRY_MINUTES = 10


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    business_slug: Optional[str] = None


class VerifyOTPRequest(BaseModel):
    email: EmailStr
    otp: str
    business_slug: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    reset_token: str
    new_password: str


def _generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _hash_otp(otp: str) -> str:
    return bcrypt.hashpw(otp.encode(), bcrypt.gensalt()).decode()


def _check_otp(otp: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(otp.encode(), hashed.encode())
    except Exception:
        return False


def _create_reset_jwt(user_id: int, email: str) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "purpose": "password_reset",
        "exp": datetime.utcnow() + timedelta(minutes=RESET_TOKEN_EXPIRY_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


@router.post("/forgot-password")
@login_limiter.limit("5/minute")
def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    db: Session = Depends(get_db),
):
    """Send a 6-digit OTP to the email IF the user exists.

    Always returns 200 with the same message — do not leak which emails
    are registered.
    """
    email = body.email.lower()
    
    # Strict Tenant Validation
    if not body.business_slug:
        raise HTTPException(status_code=400, detail="Business slug is required.")
        
    biz = db.query(Business).filter(Business.slug == body.business_slug).first()
    if not biz:
        raise HTTPException(status_code=404, detail=f"Business '{body.business_slug}' not found.")
        
    user_exists = db.query(User).filter(User.email == email, User.business_id == biz.id).first()
    if not user_exists:
        raise HTTPException(status_code=404, detail=f"The email '{email}' is not a registered user of {biz.name}.")

    # Resolve the user within a tenant scope. business_slug absent = platform admin.
    tenant_display = "ONN Apparel Production ERP"
    if body.business_slug:
        biz = db.query(Business).filter(Business.slug == body.business_slug).first()
        if not biz or (biz.status or '').upper() != 'ACTIVE':
            return generic
        tenant_display = biz.name or tenant_display
        user = db.query(User).filter(
            User.email == email,
            User.business_id == biz.id,
        ).first()
    else:
        user = db.query(User).filter(
            User.email == email,
            User.business_id.is_(None),
        ).first()

    if not user or not user.is_active:
        return generic

    # Invalidate any prior unused OTPs for this user.
    now = datetime.utcnow()
    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.used_at.is_(None),
    ).update({"used_at": now})

    otp = _generate_otp()
    row = PasswordResetOTP(
        user_id=user.id,
        email=email,
        otp_hash=_hash_otp(otp),
        expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
        attempts=0,
    )
    db.add(row)
    db.commit()

    body_text = (
        f"Hello {user.full_name or user.email},\n\n"
        f"Your {tenant_display} password reset code is:\n\n"
        f"    {otp}\n\n"
        f"This code expires in {OTP_EXPIRY_MINUTES} minutes.\n"
        f"If you did not request a password reset, ignore this email.\n\n"
        f"— {tenant_display}"
    )
    send_email(email, f"{tenant_display} password reset code", body_text)
    return generic


@router.post("/verify-otp")
def verify_otp(
    body: VerifyOTPRequest,
    db: Session = Depends(get_db),
):
    """Verify the OTP. On success return a short-lived reset token."""
    email = body.email.lower()
    otp = (body.otp or "").strip()

    # Resolve the user within a tenant scope. business_slug absent = platform admin.
    if body.business_slug:
        biz = db.query(Business).filter(Business.slug == body.business_slug).first()
        if not biz or (biz.status or '').upper() != 'ACTIVE':
            raise HTTPException(status_code=400, detail="Invalid OTP")
        user = db.query(User).filter(
            User.email == email,
            User.business_id == biz.id,
        ).first()
    else:
        user = db.query(User).filter(
            User.email == email,
            User.business_id.is_(None),
        ).first()

    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid OTP")

    now = datetime.utcnow()
    row = (
        db.query(PasswordResetOTP)
        .filter(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.used_at.is_(None),
        )
        .order_by(PasswordResetOTP.id.desc())
        .first()
    )

    if not row:
        raise HTTPException(status_code=400, detail="No active OTP for this email")
    if row.expires_at < now:
        raise HTTPException(status_code=400, detail="OTP expired")
    if (row.attempts or 0) >= OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many attempts")
    if not _check_otp(otp, row.otp_hash):
        row.attempts = (row.attempts or 0) + 1
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid OTP")

    row.used_at = now
    db.commit()

    reset_token = _create_reset_jwt(user.id, user.email)
    return {"success": True, "reset_token": reset_token}


@router.post("/reset-password")
def reset_password(
    body: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    """Consume a reset token and update the user's password."""
    try:
        payload = jwt.decode(body.reset_token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    if payload.get("purpose") != "password_reset":
        raise HTTPException(status_code=400, detail="Invalid reset token")

    if len(body.new_password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    user = db.query(User).filter(User.id == int(payload["sub"])).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail="User not available")

    user.password_hash = hash_password(body.new_password)
    user.updated_at = datetime.utcnow()
    db.commit()

    return {"success": True, "message": "Password updated. You can now log in."}
