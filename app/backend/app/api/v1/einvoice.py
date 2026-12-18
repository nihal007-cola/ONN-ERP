"""Phase 5 — e-Invoicing + e-Way Bill API."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import User, EWayBill
from ...models.pos import POSOrder
from ...security.auth import get_current_user, current_business_id
from ...core.einvoice import (
    EINVOICE_SETTING_KEYS, get_einvoice_config, set_setting,
    generate_irn, generate_eway_bill_stub,
)

router = APIRouter(prefix="/api", tags=["e-Invoice / e-Way Bill"])


def _require_admin(user: User):
    role = (getattr(user, "role", None) or "").lower()
    if role not in ("admin", "accounts", "manager"):
        raise HTTPException(403, "Only an admin or accounts user can manage e-invoicing")


# ---------------- e-invoice config ----------------
@router.get("/einvoice/config")
def get_config(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    return get_einvoice_config(db, business_id)


class EInvoiceConfigIn(BaseModel):
    einvoice_enabled: Optional[str] = None
    einvoice_gsp: Optional[str] = None
    einvoice_client_id: Optional[str] = None
    einvoice_client_secret: Optional[str] = None
    einvoice_username: Optional[str] = None
    einvoice_password: Optional[str] = None
    eway_enabled: Optional[str] = None
    eway_threshold: Optional[str] = None


@router.post("/einvoice/config")
def set_config(body: EInvoiceConfigIn, db: Session = Depends(get_db),
               user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    _require_admin(user)
    for k in EINVOICE_SETTING_KEYS:
        val = getattr(body, k, None)
        if val is not None:
            set_setting(db, business_id, k, str(val), description=f"e-invoice setting {k}")
    db.commit()
    return {"success": True, "config": get_einvoice_config(db, business_id)}


# ---------------- IRN generate / cancel ----------------
@router.post("/einvoice/generate/{order_id}")
def generate_for_order(order_id: int, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    _require_admin(user)
    o = db.query(POSOrder).filter(POSOrder.id == order_id, POSOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Order not found")
    if o.status not in ("PAID",):
        raise HTTPException(400, f"Cannot generate IRN for {o.status} order")
    fields = generate_irn(o)
    for k, v in fields.items():
        setattr(o, k, v)
    db.commit()
    return {"success": True, "order_id": o.id, "einvoice": fields}


@router.post("/einvoice/cancel/{order_id}")
def cancel_for_order(order_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    _require_admin(user)
    o = db.query(POSOrder).filter(POSOrder.id == order_id, POSOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Order not found")
    if not o.einvoice_irn:
        raise HTTPException(400, "No IRN on this order")
    o.einvoice_status = "CANCELLED"
    db.commit()
    return {"success": True, "order_id": o.id, "einvoice_status": o.einvoice_status}


# ---------------- e-way bills ----------------
class EWayBillIn(BaseModel):
    pos_order_id: Optional[int] = None
    dispatch_ref: Optional[str] = None
    payload: Optional[dict] = None


@router.get("/eway-bills")
def list_eway_bills(pos_order_id: Optional[int] = None, dispatch_ref: Optional[str] = None,
                    db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(EWayBill).filter(EWayBill.business_id == business_id)
    if pos_order_id is not None:
        q = q.filter(EWayBill.pos_order_id == pos_order_id)
    if dispatch_ref:
        q = q.filter(EWayBill.dispatch_ref == dispatch_ref)
    rows = q.order_by(EWayBill.id.desc()).limit(200).all()
    return [{
        "id": r.id, "pos_order_id": r.pos_order_id, "dispatch_ref": r.dispatch_ref,
        "eway_number": r.eway_number, "status": r.status,
        "eway_date": r.eway_date.isoformat() if r.eway_date else None,
        "valid_until": r.valid_until.isoformat() if r.valid_until else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.post("/eway-bills")
def create_eway_bill(body: EWayBillIn, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    _require_admin(user)
    cfg = get_einvoice_config(db, business_id)
    if not cfg.get("eway_enabled"):
        raise HTTPException(400, "e-way bill is not enabled (set eway_enabled=true)")
    ewb = generate_eway_bill_stub(
        db, business_id, pos_order_id=body.pos_order_id,
        dispatch_ref=body.dispatch_ref, payload=body.payload, generated_by=user.id,
    )
    db.commit(); db.refresh(ewb)
    return {"success": True, "eway_bill": {
        "id": ewb.id, "eway_number": ewb.eway_number, "status": ewb.status,
        "valid_until": ewb.valid_until.isoformat() if ewb.valid_until else None,
    }}


@router.post("/eway-bills/{ewb_id}/cancel")
def cancel_eway_bill(ewb_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    _require_admin(user)
    r = db.query(EWayBill).filter(EWayBill.id == ewb_id, EWayBill.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "E-way bill not found")
    if r.status != "GENERATED":
        raise HTTPException(400, f"E-way bill is {r.status}")
    r.status = "CANCELLED"
    db.commit()
    return {"success": True, "id": r.id, "status": r.status}
