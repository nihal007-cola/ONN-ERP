from uuid import UUID

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.core import Tenant, User
from app.security.auth import get_current_user, require_superadmin

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])


class TenantCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=64, pattern="^[a-z0-9-]+$")
    erpnext_site_name: str = Field(min_length=3, max_length=120)


class TenantOut(BaseModel):
    id: UUID
    name: str
    slug: str
    erpnext_site_name: str
    status: str
    is_active: bool
    max_users: int

    model_config = {"from_attributes": True}


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    _: User = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    if db.scalar(select(Tenant).where(Tenant.slug == payload.slug)):
        raise HTTPException(status_code=409, detail="Tenant slug already exists")
    if db.scalar(select(Tenant).where(Tenant.erpnext_site_name == payload.erpnext_site_name)):
        raise HTTPException(status_code=409, detail="ERPNext site already assigned to a tenant")

    tenant = Tenant(
        name=payload.name.strip(),
        slug=payload.slug.strip(),
        erpnext_site_name=payload.erpnext_site_name.strip(),
        status="pending",
        is_active=False,
        max_users=15,
    )
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    return tenant


@router.get("", response_model=list[TenantOut])
def list_tenants(_: User = Depends(require_superadmin), db: Session = Depends(get_db)):
    return list(db.scalars(select(Tenant)).all())


@router.get("/current", response_model=TenantOut)
def get_my_tenant(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.tenant_id:
        raise HTTPException(status_code=404, detail="User is not assigned to a tenant")
    tenant = db.get(Tenant, user.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return tenant

@router.get("/public", response_model=list[TenantOut])
def list_public_tenants(db: Session = Depends(get_db)):
    return list(db.scalars(select(Tenant).where(Tenant.is_active == True)).all())


@router.post("/{tenant_id}/approve", response_model=TenantOut)
def approve_tenant(
    tenant_id: UUID,
    _: User = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    tenant.status = "approved"
    tenant.is_active = True
    tenant.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(tenant)
    return tenant
