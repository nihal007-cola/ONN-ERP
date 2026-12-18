"""WMS6.3 — Ship-from-store: a store fulfils an online/marketplace order with a unit it holds."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store, User
from ...models.pos import ShipRequest, POSOrder, POSOrderLine, POSSession
from ...security.auth import get_current_user, current_business_id
from ...core.gst import compute_bill_breakdown, fetch_erpnext_item_price_sync, DEFAULT_STATE

router = APIRouter(prefix="/api", tags=["WMS Ship-From-Store"])


class ShipRequestIn(BaseModel):
    store_id: str
    channel: str = "ONLINE"
    external_order_ref: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = None
    customer_state: Optional[str] = None


def _ser(s: ShipRequest) -> dict:
    return {
        "id": s.id, "store_id": s.store_id, "channel": s.channel,
        "external_order_ref": s.external_order_ref,
        "customer_name": s.customer_name, "customer_phone": s.customer_phone,
        "barcode": s.barcode, "status": s.status, "pos_order_id": s.pos_order_id,
        "carrier": s.carrier, "tracking_no": s.tracking_no,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "shipped_at": s.shipped_at.isoformat() if s.shipped_at else None,
    }


@router.post("/wms/ship-requests")
def create_ship_request(body: ShipRequestIn, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    st = db.query(Store).filter(Store.id == body.store_id, Store.business_id == business_id).first()
    if not st:
        raise HTTPException(404, "Store not found")
    s = ShipRequest(
        business_id=business_id, store_id=body.store_id,
        channel=(body.channel or "ONLINE").upper(),
        external_order_ref=body.external_order_ref,
        customer_name=body.customer_name, customer_phone=body.customer_phone,
        customer_gstin=body.customer_gstin, customer_state=body.customer_state,
        status="OPEN", created_by=user.id,
    )
    db.add(s); db.commit(); db.refresh(s)
    return {"success": True, "ship_request": _ser(s)}


@router.get("/wms/ship-requests")
def list_ship_requests(status: Optional[str] = None, store_id: Optional[str] = None,
                       db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(ShipRequest).filter(ShipRequest.business_id == business_id)
    if status:
        q = q.filter(ShipRequest.status == status)
    if store_id:
        q = q.filter(ShipRequest.store_id == store_id)
    rows = q.order_by(ShipRequest.id.desc()).limit(200).all()
    return [_ser(r) for r in rows]


class ShipAssignIn(BaseModel):
    barcode: str


@router.post("/wms/ship-requests/{sr_id}/assign")
def assign_unit(sr_id: int, body: ShipAssignIn, db: Session = Depends(get_db),
                business_id: str = Depends(current_business_id)):
    s = db.query(ShipRequest).filter(ShipRequest.id == sr_id, ShipRequest.business_id == business_id).first()
    if not s:
        raise HTTPException(404, "Ship request not found")
    if s.status != "OPEN":
        raise HTTPException(400, f"Ship request is {s.status}")
    u = db.query(FGUnit).filter(
        FGUnit.barcode_id == body.barcode, FGUnit.business_id == business_id,
        FGUnit.status == "IN_STOCK", FGUnit.store_id == s.store_id,
    ).first()
    if not u:
        raise HTTPException(400, f"Unit {body.barcode} not IN_STOCK at store {s.store_id}")
    u.status = "RESERVED"
    s.barcode = body.barcode
    s.status = "RESERVED"
    db.commit()
    return {"success": True, "ship_request": _ser(s)}


@router.post("/wms/ship-requests/{sr_id}/ship")
def ship_request(sr_id: int, body: dict = None, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    s = db.query(ShipRequest).filter(ShipRequest.id == sr_id, ShipRequest.business_id == business_id).first()
    if not s:
        raise HTTPException(404, "Ship request not found")
    if s.status != "RESERVED" or not s.barcode:
        raise HTTPException(400, "Assign a unit before shipping")
    u = db.query(FGUnit).filter(FGUnit.barcode_id == s.barcode, FGUnit.business_id == business_id, FGUnit.status == "RESERVED").first()
    if not u:
        raise HTTPException(400, "Reserved unit not found")
    fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
    st_row = db.query(Store).filter(Store.id == s.store_id).first()
    store_state = (getattr(st_row, "state", None) if st_row else None) or DEFAULT_STATE
    unit_price = 0.0
    if fg:
        try:
            from .pricing import resolve_rate_for_unit
            r = resolve_rate_for_unit(db, business_id, fg.id, store_id=s.store_id, price_type="RSP")
            if r is not None:
                unit_price = float(r)
        except Exception:
            pass
        if not unit_price and fg.fg_code:
            unit_price = float(fetch_erpnext_item_price_sync(fg.fg_code) or 0)
    b = compute_bill_breakdown(
        [{"barcode_id": s.barcode, "fg_code": fg.fg_code if fg else "",
          "design_name": fg.design_name if fg else "", "color": fg.color if fg else "",
          "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
          "unit_price": unit_price, "qty": 1}],
        store_state=store_state, customer_state=s.customer_state, customer_gstin=s.customer_gstin,
    )
    from .pos import _next_invoice_number
    inv_no = _next_invoice_number(db, business_id, s.store_id)
    bl = b["lines"][0]
    order = POSOrder(
        business_id=business_id, store_id=s.store_id, cashier_id=user.id,
        total_amount=b["taxable_value"], paid_amount=b["grand_total"],
        payment_method="PREPAID", status="PAID", invoice_number=inv_no,
        channel=s.channel, customer_name=s.customer_name, customer_phone=s.customer_phone,
        customer_gstin=s.customer_gstin, customer_state=s.customer_state or store_state,
        taxable_value=b["taxable_value"], discount_total=b["discount_total"],
        cgst_total=b["cgst_total"], sgst_total=b["sgst_total"], igst_total=b["igst_total"],
        round_off=b["round_off"], grand_total=b["grand_total"], tenders_json=json.dumps([]),
    )
    db.add(order); db.flush()
    db.add(POSOrderLine(
        pos_order_id=order.id, barcode=s.barcode, master_fg_id=u.master_fg_id,
        unit_price=bl["unit_price"], qty=1, hsn_code=bl["hsn_code"], tax_rate=bl["tax_rate"],
        cgst_amount=bl["cgst_amount"], sgst_amount=bl["sgst_amount"], igst_amount=bl["igst_amount"],
        discount_pct=bl["discount_pct"], discount_amount=bl["discount_amount"],
        line_taxable=bl["line_taxable"], line_total=bl["line_total"],
        fg_code=bl["fg_code"], design_name=bl["design_name"], color=bl["color"], size=bl["size"],
    ))
    u.status = "SOLD"
    s.pos_order_id = order.id
    s.status = "SHIPPED"
    s.shipped_at = datetime.now()
    if body:
        s.carrier = body.get("carrier") or s.carrier
        s.tracking_no = body.get("tracking_no") or s.tracking_no
    db.commit()
    return {"success": True, "ship_request": _ser(s), "invoice_number": inv_no, "order_id": order.id}


@router.post("/wms/ship-requests/{sr_id}/cancel")
def cancel_ship_request(sr_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    s = db.query(ShipRequest).filter(ShipRequest.id == sr_id, ShipRequest.business_id == business_id).first()
    if not s:
        raise HTTPException(404, "Ship request not found")
    if s.status in ("SHIPPED", "CANCELLED"):
        raise HTTPException(400, f"Ship request is {s.status}")
    if s.barcode:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == s.barcode, FGUnit.business_id == business_id).first()
        if u and u.status == "RESERVED":
            u.status = "IN_STOCK"
    s.status = "CANCELLED"
    db.commit()
    return {"success": True, "ship_request_id": s.id, "status": s.status}
