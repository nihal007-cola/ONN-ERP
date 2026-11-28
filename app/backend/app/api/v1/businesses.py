"""Public business discovery + platform-admin CRUD.

Public endpoints (no auth):
  - GET /api/businesses/public — for the login dropdown.

Admin endpoints (platform admin only, i.e. user.business_id IS NULL):
  - GET    /api/businesses/                    list all tenants
  - POST   /api/businesses/                    create tenant
  - PUT    /api/businesses/{id}                update tenant
  - POST   /api/businesses/{id}/suspend        flip status -> SUSPENDED
  - POST   /api/businesses/{id}/activate       flip status -> ACTIVE

Security notes:
  - Public payload is minimal: slug + name only, ACTIVE only, rate-limited.
  - Admin endpoints require a token whose user.business_id is NULL. A tenant
    user (even role=admin) is rejected: cross-tenant management must be
    impossible from inside a tenant.
"""
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import Business, User
from ...security.auth import get_current_user

from slowapi import Limiter
from slowapi.util import get_remote_address

router = APIRouter(prefix="/api/businesses", tags=["Businesses"])

public_limiter = Limiter(key_func=get_remote_address)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")


def _require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    """Only platform admins (business_id IS NULL) may manage tenants."""
    if current_user.business_id is not None:
        raise HTTPException(status_code=403, detail="Platform admin only")
    if (current_user.role or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Platform admin only")
    return current_user


# ---------- Public ----------

@router.get("/public")
@public_limiter.limit("60/minute")
def list_public_businesses(request: Request, db: Session = Depends(get_db)):
    rows = (
        db.query(Business)
        .filter(Business.status == "ACTIVE")
        .order_by(Business.name.asc())
        .all()
    )
    return [{"slug": b.slug, "name": b.name} for b in rows]


# ---------- Current user's business ----------

@router.get("/me")
def get_my_business(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the caller's own business record. Platform admins (business_id
    NULL) get 404 — they have no tenant context."""
    if not current_user.business_id:
        raise HTTPException(status_code=404, detail="No business for this user")
    biz = db.query(Business).filter(Business.id == current_user.business_id).first()
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found")
    return _serialize(biz)


# ---------- Admin schemas ----------

class BusinessCreate(BaseModel):
    id: str = Field(..., min_length=3, max_length=50)
    slug: str = Field(..., min_length=3, max_length=50)
    name: str = Field(..., min_length=1, max_length=200)
    legal_name: Optional[str] = None
    gst_no: Optional[str] = None
    pan_no: Optional[str] = None
    address: Optional[str] = None
    state: Optional[str] = None
    logo_path: Optional[str] = None


class BusinessUpdate(BaseModel):
    name: Optional[str] = None
    legal_name: Optional[str] = None
    gst_no: Optional[str] = None
    pan_no: Optional[str] = None
    address: Optional[str] = None
    state: Optional[str] = None
    logo_path: Optional[str] = None
    status: Optional[str] = None


def _serialize(b: Business) -> dict:
    return {
        "id": b.id,
        "slug": b.slug,
        "name": b.name,
        "legal_name": b.legal_name,
        "gst_no": b.gst_no,
        "pan_no": b.pan_no,
        "address": b.address,
        "state": b.state,
        "logo_path": b.logo_path,
        "status": b.status,
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "updated_at": b.updated_at.isoformat() if b.updated_at else None,
    }


# ---------- Admin endpoints ----------

@router.get("/")
def list_businesses(
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    rows = db.query(Business).order_by(Business.created_at.desc()).all()
    return [_serialize(b) for b in rows]


@router.post("/")
def create_business(
    body: BusinessCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    slug = body.slug.strip().lower()
    if not SLUG_RE.match(slug):
        raise HTTPException(status_code=400, detail="slug must be 3-50 chars, lowercase letters/digits/hyphens, no leading/trailing hyphen")
    if db.query(Business).filter(Business.id == body.id).first():
        raise HTTPException(status_code=409, detail="Business id already exists")
    if db.query(Business).filter(Business.slug == slug).first():
        raise HTTPException(status_code=409, detail="Business slug already exists")

    biz = Business(
        id=body.id.strip(),
        slug=slug,
        name=body.name.strip(),
        legal_name=body.legal_name,
        gst_no=body.gst_no,
        pan_no=body.pan_no,
        address=body.address,
        state=body.state,
        logo_path=body.logo_path,
        status="ACTIVE",
    )
    db.add(biz)
    db.commit()
    db.refresh(biz)
    return {"success": True, "business": _serialize(biz)}


@router.put("/{business_id}")
def update_business(
    business_id: str,
    body: BusinessUpdate,
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    biz = db.query(Business).filter(Business.id == business_id).first()
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found")
    if body.name is not None:
        biz.name = body.name.strip()
    if body.legal_name is not None:
        biz.legal_name = body.legal_name
    if body.gst_no is not None:
        biz.gst_no = body.gst_no
    if body.pan_no is not None:
        biz.pan_no = body.pan_no
    if body.address is not None:
        biz.address = body.address
    if body.state is not None:
        biz.state = body.state
    if body.logo_path is not None:
        biz.logo_path = body.logo_path
    if body.status is not None:
        if body.status.upper() not in ("ACTIVE", "SUSPENDED"):
            raise HTTPException(status_code=400, detail="status must be ACTIVE or SUSPENDED")
        biz.status = body.status.upper()
    biz.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(biz)
    return {"success": True, "business": _serialize(biz)}


@router.post("/{business_id}/suspend")
def suspend_business(
    business_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    biz = db.query(Business).filter(Business.id == business_id).first()
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found")
    biz.status = "SUSPENDED"
    biz.updated_at = datetime.utcnow()
    db.commit()
    return {"success": True, "business": _serialize(biz)}


@router.post("/{business_id}/activate")
def activate_business(
    business_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(_require_platform_admin),
):
    biz = db.query(Business).filter(Business.id == business_id).first()
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found")
    biz.status = "ACTIVE"
    biz.updated_at = datetime.utcnow()
    db.commit()
    return {"success": True, "business": _serialize(biz)}
