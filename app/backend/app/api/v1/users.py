"""User management — platform-admin only.

Every endpoint here requires a platform admin (user.business_id IS NULL and
role='admin'). Tenant admins cannot create or manage users; that is a
deliberate v1 policy so that the user list stays controlled from one place.

Routes:
  GET    /api/users/           list all users (across tenants)
  POST   /api/users/           create a user
  PUT    /api/users/{id}       update name/role/is_active/password
  DELETE /api/users/{id}       soft-delete (is_active=false)
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import Business, User
from ...security.auth import get_current_user, hash_password

router = APIRouter(prefix="/api/users", tags=["Users"])

VALID_ROLES = ("admin", "manager", "viewer")


def _require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.business_id is not None:
        raise HTTPException(status_code=403, detail="Platform admin only")
    if (current_user.role or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Platform admin only")
    return current_user


def _serialize(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "business_id": u.business_id,
        "is_active": bool(u.is_active),
        "last_login": u.last_login.isoformat() if u.last_login else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


# ---------- Schemas ----------

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    full_name: Optional[str] = None
    role: str = "viewer"
    business_id: Optional[str] = None  # NULL = platform admin


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


# ---------- Endpoints ----------

@router.get("/")
def list_users(
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    rows = db.query(User).order_by(User.id.asc()).all()
    return [_serialize(u) for u in rows]


@router.post("/")
def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    email = body.email.strip().lower()
    role = (body.role or "viewer").lower()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"role must be one of {VALID_ROLES}")

    # Normalize empty string to None so the client can send "" for platform admin.
    business_id = body.business_id
    if isinstance(business_id, str) and business_id.strip() == "":
        business_id = None

    # business_id validation
    if business_id is not None:
        biz = db.query(Business).filter(Business.id == business_id).first()
        if not biz:
            raise HTTPException(status_code=404, detail="Business not found")
        if (biz.status or "").upper() != "ACTIVE":
            raise HTTPException(status_code=400, detail="Cannot add user to a non-ACTIVE business")

    # Uniqueness: (business_id, email)
    q = db.query(User).filter(User.email == email)
    if business_id is None:
        q = q.filter(User.business_id.is_(None))
    else:
        q = q.filter(User.business_id == business_id)
    existing = q.first()
    if existing:
        raise HTTPException(status_code=409, detail="A user with this email already exists in this business")

    u = User(
        email=email,
        password_hash=hash_password(body.password),
        full_name=(body.full_name or email.split("@")[0]).strip(),
        role=role,
        is_active=True,
        business_id=business_id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"success": True, "user": _serialize(u)}


@router.put("/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_platform_admin),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    if body.full_name is not None:
        u.full_name = body.full_name.strip()
    if body.role is not None:
        role = body.role.lower()
        if role not in VALID_ROLES:
            raise HTTPException(status_code=400, detail=f"role must be one of {VALID_ROLES}")
        # Do not let the platform admin demote themselves out of admin.
        if u.id == admin.id and role != "admin":
            raise HTTPException(status_code=400, detail="Cannot demote yourself")
        u.role = role
    if body.is_active is not None:
        if u.id == admin.id and body.is_active is False:
            raise HTTPException(status_code=400, detail="Cannot deactivate yourself")
        u.is_active = body.is_active
    if body.password is not None:
        if len(body.password) < 8:
            raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
        u.password_hash = hash_password(body.password)
        u.updated_at = datetime.utcnow()

    db.commit()
    db.refresh(u)
    return {"success": True, "user": _serialize(u)}


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_platform_admin),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if u.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    u.is_active = False
    u.updated_at = datetime.utcnow()
    db.commit()
    return {"success": True, "message": "User deactivated"}
