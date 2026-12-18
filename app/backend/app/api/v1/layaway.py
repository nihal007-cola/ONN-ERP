"""PO4.4 — Layaways (Ginesys parity).

Reserve FG units with a partial payment; units held (status=RESERVED) so they
cannot be sold elsewhere; customer pays balance over time; on full payment a
final invoice is generated and units become SOLD. Cancel/expire releases units
back to IN_STOCK.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store, User
from ...models.pos import (
    POSLayaway,
    POSLayawayLine,
    POSLayawayPayment,
    POSOrder,
    POSOrderLine,
    POSSession,
)
from ...security.auth import get_current_user, current_business_id
from ...core.gst import compute_bill_breakdown, DEFAULT_STATE

router = APIRouter(prefix="/api", tags=["POS Layaway"])


class LayawayLineIn(BaseModel):
    barcode: str
    qty: int = 1


class LayawayCreateIn(BaseModel):
    store_id: str
    customer_name: str
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = None
    customer_state: Optional[str] = None
    lines: list[LayawayLineIn]
    initial_payment: float = 0
    expires_in_days: Optional[int] = 30


class LayawayPaymentIn(BaseModel):
    amount: float
    method: str = "CASH"
    ref: Optional[str] = None


def _serialize_layaway(l: POSLayaway, lines: list[POSLayawayLine] | None = None, payments: list[POSLayawayPayment] | None = None) -> dict:
    out = {
        "id": l.id, "store_id": l.store_id,
        "customer_name": l.customer_name, "customer_phone": l.customer_phone,
        "customer_gstin": l.customer_gstin, "customer_state": l.customer_state,
        "status": l.status,
        "total_amount": float(l.total_amount or 0),
        "paid_amount": float(l.paid_amount or 0),
        "balance_amount": float(l.balance_amount or 0),
        "expires_at": l.expires_at.isoformat() if l.expires_at else None,
        "pos_order_id": l.pos_order_id,
        "created_at": l.created_at.isoformat() if l.created_at else None,
        "completed_at": l.completed_at.isoformat() if l.completed_at else None,
    }
    if lines is not None:
        out["lines"] = [{
            "barcode": x.barcode, "master_fg_id": x.master_fg_id,
            "unit_price": float(x.unit_price or 0), "qty": x.qty,
            "fg_code": x.fg_code, "design_name": x.design_name,
            "color": x.color, "size": x.size,
        } for x in lines]
    if payments is not None:
        out["payments"] = [{
            "id": p.id, "amount": float(p.amount or 0), "method": p.method,
            "ref": p.ref, "created_at": p.created_at.isoformat() if p.created_at else None,
        } for p in payments]
    return out


@router.post("/pos/layaways")
def create_layaway(
    body: LayawayCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    if not body.lines:
        raise HTTPException(400, "At least one line required")
    st_row = db.query(Store).filter(Store.id == body.store_id, Store.business_id == business_id).first()
    if not st_row:
        raise HTTPException(404, "Store not found")
    store_state = (getattr(st_row, "state", None) or DEFAULT_STATE)

    lines_payload = []
    units = []
    for l in body.lines:
        u = db.query(FGUnit).filter(
            FGUnit.barcode_id == l.barcode, FGUnit.business_id == business_id,
            FGUnit.status == "IN_STOCK", FGUnit.store_id == body.store_id,
        ).first()
        if not u:
            raise HTTPException(400, f"Unit {l.barcode} not available IN_STOCK at store {body.store_id}")
        fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
        # resolve price RSP / ERPNext fallback
        unit_price = 0.0
        if fg:
            try:
                from .pricing import resolve_rate_for_unit
                r = resolve_rate_for_unit(db, business_id, fg.id, store_id=body.store_id, price_type="RSP")
                if r is not None:
                    unit_price = float(r)
            except Exception:
                pass
            if not unit_price and fg.fg_code:
                from ...core.gst import fetch_erpnext_item_price_sync
                unit_price = float(fetch_erpnext_item_price_sync(fg.fg_code) or 0)
        lines_payload.append({
            "barcode_id": l.barcode,
            "fg_code": fg.fg_code if fg else "",
            "design_name": fg.design_name if fg else "",
            "color": fg.color if fg else "",
            "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
            "unit_price": unit_price, "qty": l.qty,
        })
        units.append((u, fg))

    b = compute_bill_breakdown(
        lines_payload, store_state=store_state,
        customer_state=body.customer_state, customer_gstin=body.customer_gstin,
    )
    total = float(b["grand_total"])
    initial = float(body.initial_payment or 0)
    if initial < 0:
        raise HTTPException(400, "initial_payment must be >= 0")
    if initial > total + 1e-6:
        raise HTTPException(400, f"initial_payment {initial} exceeds total {total}")

    lay = POSLayaway(
        business_id=business_id, store_id=body.store_id,
        customer_name=body.customer_name, customer_phone=body.customer_phone,
        customer_gstin=body.customer_gstin, customer_state=body.customer_state,
        status="ACTIVE", total_amount=total, paid_amount=initial,
        balance_amount=round(total - initial, 2),
        expires_at=(datetime.now() + timedelta(days=body.expires_in_days)) if body.expires_in_days else None,
        created_by=user.id,
    )
    db.add(lay); db.flush()

    for lp, (u, fg) in zip(lines_payload, units):
        db.add(POSLayawayLine(
            layaway_id=lay.id, barcode=lp["barcode_id"],
            master_fg_id=str(fg.id) if fg else None,
            unit_price=lp["unit_price"], qty=lp["qty"],
            fg_code=lp["fg_code"], design_name=lp["design_name"],
            color=lp["color"], size=lp["size"],
        ))
        # hold the physical unit
        u.status = "RESERVED"

    if initial > 0:
        db.add(POSLayawayPayment(
            layaway_id=lay.id, amount=initial, method="CASH",
            ref="initial", created_by=user.id,
        ))

    db.commit(); db.refresh(lay)
    return {"success": True, "layaway": _serialize_layaway(lay), "breakdown": b}


@router.post("/pos/layaways/{layaway_id}/payment")
def layaway_payment(
    layaway_id: int,
    body: LayawayPaymentIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    lay = db.query(POSLayaway).filter(POSLayaway.id == layaway_id, POSLayaway.business_id == business_id).first()
    if not lay:
        raise HTTPException(404, "Layaway not found")
    if lay.status != "ACTIVE":
        raise HTTPException(400, f"Layaway is {lay.status}")
    amt = float(body.amount or 0)
    if amt <= 0:
        raise HTTPException(400, "amount must be > 0")
    if amt > float(lay.balance_amount or 0) + 1e-6:
        raise HTTPException(400, f"amount {amt} exceeds balance {lay.balance_amount}")
    lay.paid_amount = float(lay.paid_amount or 0) + amt
    lay.balance_amount = round(float(lay.total_amount or 0) - float(lay.paid_amount or 0), 2)
    db.add(POSLayawayPayment(
        layaway_id=lay.id, amount=amt, method=body.method, ref=body.ref, created_by=user.id,
    ))
    db.commit(); db.refresh(lay)
    return {"success": True, "layaway": _serialize_layaway(lay)}


@router.post("/pos/layaways/{layaway_id}/complete")
def layaway_complete(
    layaway_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    lay = db.query(POSLayaway).filter(POSLayaway.id == layaway_id, POSLayaway.business_id == business_id).first()
    if not lay:
        raise HTTPException(404, "Layaway not found")
    if lay.status != "ACTIVE":
        raise HTTPException(400, f"Layaway is {lay.status}")
    if float(lay.balance_amount or 0) > 1e-6:
        raise HTTPException(400, f"Balance {lay.balance_amount} still outstanding")
    lines = db.query(POSLayawayLine).filter(POSLayawayLine.layaway_id == lay.id).all()
    if not lines:
        raise HTTPException(400, "No lines to invoice")

    # Build the final POS order (mirrors pos_sale minimal path; ERPNext push optional)
    order = POSOrder(
        business_id=business_id, store_id=lay.store_id,
        total_amount=lay.total_amount, paid_amount=lay.total_amount,
        payment_method="LAYAWAY", status="PAID",
        customer_name=lay.customer_name, customer_phone=lay.customer_phone,
        customer_gstin=lay.customer_gstin, customer_state=lay.customer_state,
        taxable_value=0, discount_total=0, cgst_total=0, sgst_total=0, igst_total=0,
        round_off=0, grand_total=lay.total_amount,
    )
    db.add(order); db.flush()

    for ln in lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == ln.barcode, FGUnit.business_id == business_id).first()
        db.add(POSOrderLine(
            pos_order_id=order.id, barcode=ln.barcode,
            master_fg_id=ln.master_fg_id, unit_price=ln.unit_price, qty=ln.qty,
            line_taxable=ln.unit_price * ln.qty, line_total=ln.unit_price * ln.qty,
            fg_code=ln.fg_code, design_name=ln.design_name, color=ln.color, size=ln.size,
        ))
        if u:
            u.status = "SOLD"

    lay.status = "COMPLETED"
    lay.pos_order_id = order.id
    lay.completed_at = datetime.now()
    db.commit()
    return {"success": True, "layaway_id": lay.id, "order_id": order.id, "status": lay.status}


@router.post("/pos/layaways/{layaway_id}/cancel")
def layaway_cancel(
    layaway_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    lay = db.query(POSLayaway).filter(POSLayaway.id == layaway_id, POSLayaway.business_id == business_id).first()
    if not lay:
        raise HTTPException(404, "Layaway not found")
    if lay.status not in ("ACTIVE", "EXPIRED"):
        raise HTTPException(400, f"Layaway is {lay.status}")
    lines = db.query(POSLayawayLine).filter(POSLayawayLine.layaway_id == lay.id).all()
    for ln in lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == ln.barcode, FGUnit.business_id == business_id).first()
        if u and u.status == "RESERVED":
            u.status = "IN_STOCK"
    lay.status = "CANCELLED"
    db.commit()
    return {"success": True, "layaway_id": lay.id, "status": lay.status}


@router.get("/pos/layaways")
def list_layaways(
    status: Optional[str] = None,
    store_id: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(POSLayaway).filter(POSLayaway.business_id == business_id)
    if status:
        q = q.filter(POSLayaway.status == status)
    if store_id:
        q = q.filter(POSLayaway.store_id == store_id)
    rows = q.order_by(POSLayaway.id.desc()).limit(200).all()
    return [_serialize_layaway(r) for r in rows]


@router.get("/pos/layaways/{layaway_id}")
def get_layaway(
    layaway_id: int,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    lay = db.query(POSLayaway).filter(POSLayaway.id == layaway_id, POSLayaway.business_id == business_id).first()
    if not lay:
        raise HTTPException(404, "Layaway not found")
    lines = db.query(POSLayawayLine).filter(POSLayawayLine.layaway_id == lay.id).all()
    payments = db.query(POSLayawayPayment).filter(POSLayawayPayment.layaway_id == lay.id).order_by(POSLayawayPayment.id.asc()).all()
    return _serialize_layaway(lay, lines=lines, payments=payments)
