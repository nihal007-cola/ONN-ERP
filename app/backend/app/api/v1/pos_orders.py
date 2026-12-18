"""PO4.9 — POS order management (Ginesys parity).

- Order list / detail / void (void reverses a PAID sale: status VOID + units back IN_STOCK)
- Held bills: hold a cart, list, resume (repopulate cart), cancel.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, User
from ...models.pos import POSOrder, POSOrderLine, POSHeldBill
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["POS Orders"])


# ============== ORDER LIST / DETAIL / VOID ==============
def _order_summary(o: POSOrder) -> dict:
    return {
        "id": o.id, "invoice_number": o.invoice_number, "store_id": o.store_id,
        "session_id": o.session_id, "channel": o.channel, "status": o.status,
        "customer_name": o.customer_name, "customer_phone": o.customer_phone,
        "grand_total": float(o.grand_total or 0),
        "taxable_value": float(o.taxable_value or 0),
        "discount_total": float(o.discount_total or 0),
        "payment_method": o.payment_method,
        "erpnext_invoice": o.erpnext_invoice,
        "created_at": o.created_at.isoformat() if o.created_at else None,
    }


@router.get("/pos/orders")
def list_orders(
    status: Optional[str] = None,
    store_id: Optional[str] = None,
    session_id: Optional[int] = None,
    channel: Optional[str] = None,
    invoice_number: Optional[str] = None,
    customer_phone: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(POSOrder).filter(POSOrder.business_id == business_id)
    if status:
        q = q.filter(POSOrder.status == status)
    if store_id:
        q = q.filter(POSOrder.store_id == store_id)
    if session_id is not None:
        q = q.filter(POSOrder.session_id == session_id)
    if channel:
        q = q.filter(POSOrder.channel == channel)
    if invoice_number:
        q = q.filter(POSOrder.invoice_number.ilike(f"%{invoice_number}%"))
    if customer_phone:
        q = q.filter(POSOrder.customer_phone == customer_phone)
    if date_from:
        q = q.filter(POSOrder.created_at >= datetime.fromisoformat(date_from))
    if date_to:
        q = q.filter(POSOrder.created_at <= datetime.fromisoformat(date_to))
    total = q.count()
    rows = q.order_by(POSOrder.id.desc()).offset(max(offset, 0)).limit(min(max(limit, 1), 500)).all()
    return {"total": total, "limit": limit, "offset": offset, "orders": [_order_summary(o) for o in rows]}


@router.get("/pos/orders/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(POSOrder).filter(POSOrder.id == order_id, POSOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Order not found")
    lines = db.query(POSOrderLine).filter(POSOrderLine.pos_order_id == order_id).order_by(POSOrderLine.id.asc()).all()
    out = _order_summary(o)
    out["cgst_total"] = float(o.cgst_total or 0)
    out["sgst_total"] = float(o.sgst_total or 0)
    out["igst_total"] = float(o.igst_total or 0)
    out["round_off"] = float(o.round_off or 0)
    out["customer_gstin"] = o.customer_gstin
    out["customer_state"] = o.customer_state
    out["einvoice_irn"] = o.einvoice_irn
    out["einvoice_qr"] = o.einvoice_qr
    out["einvoice_status"] = o.einvoice_status
    out["einvoice_ack_no"] = o.einvoice_ack_no
    out["einvoice_ack_date"] = o.einvoice_ack_date.isoformat() if o.einvoice_ack_date else None
    try:
        out["tenders"] = json.loads(o.tenders_json or "[]")
    except Exception:
        out["tenders"] = []
    out["lines"] = [{
        "barcode": l.barcode, "qty": l.qty, "unit_price": float(l.unit_price or 0),
        "hsn_code": l.hsn_code, "tax_rate": float(l.tax_rate or 0),
        "cgst_amount": float(l.cgst_amount or 0), "sgst_amount": float(l.sgst_amount or 0),
        "igst_amount": float(l.igst_amount or 0),
        "discount_pct": float(l.discount_pct or 0), "discount_amount": float(l.discount_amount or 0),
        "line_taxable": float(l.line_taxable or 0), "line_total": float(l.line_total or 0),
        "fg_code": l.fg_code, "design_name": l.design_name, "color": l.color, "size": l.size,
    } for l in lines]
    return out


@router.post("/pos/orders/{order_id}/void")
def void_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    role = (getattr(user, "role", None) or "").lower()
    if role not in ("admin", "manager", "store_manager"):
        raise HTTPException(403, "Only a manager or admin can void an order")
    o = db.query(POSOrder).filter(POSOrder.id == order_id, POSOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Order not found")
    if o.status != "PAID":
        raise HTTPException(400, f"Only PAID orders can be voided (this is {o.status})")
    lines = db.query(POSOrderLine).filter(POSOrderLine.pos_order_id == order_id).all()
    for l in lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == l.barcode, FGUnit.business_id == business_id).first()
        if u and u.status == "SOLD":
            u.status = "IN_STOCK"
    o.status = "VOID"
    db.commit()
    return {"success": True, "order_id": o.id, "status": o.status, "units_released": len(lines)}


# ============== HELD BILLS ==============
class HeldBillIn(BaseModel):
    store_id: str
    session_id: Optional[int] = None
    label: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = None
    customer_state: Optional[str] = None
    lines: list[dict]
    bill_discount: float = 0
    bill_discount_type: str = "AMOUNT"
    coupon_code: Optional[str] = None


def _held_bill_dict(h: POSHeldBill, with_lines: bool = False) -> dict:
    out = {
        "id": h.id, "store_id": h.store_id, "session_id": h.session_id,
        "label": h.label, "customer_name": h.customer_name, "customer_phone": h.customer_phone,
        "customer_gstin": h.customer_gstin, "customer_state": h.customer_state,
        "bill_discount": float(h.bill_discount or 0), "bill_discount_type": h.bill_discount_type,
        "coupon_code": h.coupon_code, "status": h.status,
        "created_at": h.created_at.isoformat() if h.created_at else None,
        "resumed_at": h.resumed_at.isoformat() if h.resumed_at else None,
    }
    if with_lines:
        try:
            out["lines"] = json.loads(h.lines_json or "[]")
        except Exception:
            out["lines"] = []
    return out


@router.post("/pos/held-bills")
def hold_bill(
    body: HeldBillIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    if not body.lines:
        raise HTTPException(400, "At least one line required to hold a bill")
    h = POSHeldBill(
        business_id=business_id, store_id=body.store_id, session_id=body.session_id,
        cashier_id=user.id, label=body.label,
        customer_name=body.customer_name, customer_phone=body.customer_phone,
        customer_gstin=body.customer_gstin, customer_state=body.customer_state,
        lines_json=json.dumps(body.lines), bill_discount=body.bill_discount,
        bill_discount_type=body.bill_discount_type, coupon_code=body.coupon_code,
        status="HOLD",
    )
    db.add(h); db.commit(); db.refresh(h)
    return {"success": True, "held_bill": _held_bill_dict(h, with_lines=True)}


@router.get("/pos/held-bills")
def list_held_bills(
    status: Optional[str] = "HOLD",
    store_id: Optional[str] = None,
    session_id: Optional[int] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(POSHeldBill).filter(POSHeldBill.business_id == business_id)
    if status:
        q = q.filter(POSHeldBill.status == status)
    if store_id:
        q = q.filter(POSHeldBill.store_id == store_id)
    if session_id is not None:
        q = q.filter(POSHeldBill.session_id == session_id)
    rows = q.order_by(POSHeldBill.id.desc()).limit(200).all()
    return [_held_bill_dict(h) for h in rows]


@router.get("/pos/held-bills/{held_id}")
def get_held_bill(held_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    h = db.query(POSHeldBill).filter(POSHeldBill.id == held_id, POSHeldBill.business_id == business_id).first()
    if not h:
        raise HTTPException(404, "Held bill not found")
    return _held_bill_dict(h, with_lines=True)


@router.post("/pos/held-bills/{held_id}/resume")
def resume_held_bill(held_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    h = db.query(POSHeldBill).filter(POSHeldBill.id == held_id, POSHeldBill.business_id == business_id).first()
    if not h:
        raise HTTPException(404, "Held bill not found")
    if h.status != "HOLD":
        raise HTTPException(400, f"Held bill is {h.status}")
    h.status = "RESUMED"
    h.resumed_at = datetime.now()
    db.commit()
    return {"success": True, "held_bill": _held_bill_dict(h, with_lines=True)}


@router.post("/pos/held-bills/{held_id}/cancel")
def cancel_held_bill(held_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    h = db.query(POSHeldBill).filter(POSHeldBill.id == held_id, POSHeldBill.business_id == business_id).first()
    if not h:
        raise HTTPException(404, "Held bill not found")
    if h.status != "HOLD":
        raise HTTPException(400, f"Held bill is {h.status}")
    h.status = "CANCELLED"
    db.commit()
    return {"success": True, "held_bill_id": h.id, "status": h.status}
