from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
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


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ApproveRequest(BaseModel):
    role: str = Field(default="operator", pattern="^(superadmin|tenant_admin|operator|viewer)$")
    tenant_id: UUID | None = None


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    status: str
    tenant_id: UUID | None

    model_config = {"from_attributes": True}


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email already registered")

    is_bootstrap_admin = (
        email == settings.admin_email.lower().strip()
        and db.scalar(select(User).where(User.role == "superadmin")) is None
    )

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="superadmin" if is_bootstrap_admin else "operator",
        status="approved" if is_bootstrap_admin else "pending",
        approved_at=datetime.now(timezone.utc) if is_bootstrap_admin else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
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
    if payload.tenant_id and not db.get(Tenant, payload.tenant_id):
        raise HTTPException(status_code=404, detail="Tenant not found")

    user.status = "approved"
    user.role = payload.role
    user.tenant_id = payload.tenant_id
    user.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return user
