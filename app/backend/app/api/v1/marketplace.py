"""WMS6.4 — Marketplace order intake (Amazon/Flipkart/Myntra/Shopify + generic)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store, User
from ...models.pos import MarketplaceOrder, MarketplaceOrderLine, ShipRequest
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["Marketplace Orders"])

VALID_CHANNELS = {"AMAZON", "FLIPKART", "MYNTRA", "SHOPIFY", "OTHER"}


class MPLineIn(BaseModel):
    sku: Optional[str] = None
    design_name: Optional[str] = None
    color: Optional[str] = None
    size: Optional[str] = None
    qty: int = 1
    unit_price: float = 0


class MPOrderIn(BaseModel):
    channel: str
    external_order_id: str
    external_order_date: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_phone: Optional[str] = None
    buyer_email: Optional[str] = None
    shipping_address: Optional[str] = None
    buyer_state: Optional[str] = None
    buyer_gstin: Optional[str] = None
    total_amount: float = 0
    lines: list[MPLineIn] = []
    raw_payload: Optional[dict] = None


def _ser(o: MarketplaceOrder, with_lines: bool = False) -> dict:
    out = {
        "id": o.id, "channel": o.channel, "external_order_id": o.external_order_id,
        "external_order_date": o.external_order_date.isoformat() if o.external_order_date else None,
        "buyer_name": o.buyer_name, "buyer_phone": o.buyer_phone, "buyer_email": o.buyer_email,
        "shipping_address": o.shipping_address, "buyer_state": o.buyer_state, "buyer_gstin": o.buyer_gstin,
        "total_amount": float(o.total_amount or 0), "status": o.status,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "processed_at": o.processed_at.isoformat() if o.processed_at else None,
    }
    if with_lines:
        out["raw_payload"] = o.raw_payload
    return out


def _create_one(db: Session, business_id: str, body: MPOrderIn) -> tuple[Optional[MarketplaceOrder], bool]:
    """Returns (order, created). If duplicate channel+external_order_id -> (existing, False)."""
    channel = (body.channel or "OTHER").upper()
    if channel not in VALID_CHANNELS:
        raise HTTPException(400, f"channel must be one of {sorted(VALID_CHANNELS)}")
    existing = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.business_id == business_id,
        MarketplaceOrder.channel == channel,
        MarketplaceOrder.external_order_id == body.external_order_id,
    ).first()
    if existing:
        return existing, False
    o = MarketplaceOrder(
        business_id=business_id, channel=channel,
        external_order_id=body.external_order_id,
        external_order_date=datetime.fromisoformat(body.external_order_date) if body.external_order_date else None,
        buyer_name=body.buyer_name, buyer_phone=body.buyer_phone, buyer_email=body.buyer_email,
        shipping_address=body.shipping_address, buyer_state=body.buyer_state, buyer_gstin=body.buyer_gstin,
        total_amount=body.total_amount, status="NEW",
        raw_payload=json.dumps(body.raw_payload or {}, separators=(",", ":")),
    )
    db.add(o); db.flush()
    for ln in body.lines:
        db.add(MarketplaceOrderLine(
            order_id=o.id, sku=ln.sku, design_name=ln.design_name,
            color=ln.color, size=ln.size, qty=ln.qty,
            unit_price=ln.unit_price, line_total=round(ln.qty * ln.unit_price, 2),
        ))
    return o, True


@router.post("/marketplace/orders")
def intake_order(body: MPOrderIn, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    o, created = _create_one(db, business_id, body)
    db.commit(); db.refresh(o)
    return {"success": True, "created": created, "order": _ser(o)}


@router.post("/marketplace/orders/bulk")
def intake_bulk(orders: list[MPOrderIn], db: Session = Depends(get_db),
                user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    created_ids, skipped = [], []
    for body in orders:
        o, created = _create_one(db, business_id, body)
        if created:
            created_ids.append(o.id)
        else:
            skipped.append({"channel": o.channel, "external_order_id": o.external_order_id})
    db.commit()
    return {"success": True, "created": created_ids, "skipped_duplicates": skipped}


@router.get("/marketplace/orders")
def list_orders(channel: Optional[str] = None, status: Optional[str] = None,
                db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(MarketplaceOrder).filter(MarketplaceOrder.business_id == business_id)
    if channel:
        q = q.filter(MarketplaceOrder.channel == channel.upper())
    if status:
        q = q.filter(MarketplaceOrder.status == status.upper())
    rows = q.order_by(MarketplaceOrder.id.desc()).limit(200).all()
    return [_ser(o) for o in rows]


@router.get("/marketplace/orders/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Marketplace order not found")
    lines = db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).all()
    out = _ser(o, with_lines=True)
    out["lines"] = [{
        "sku": l.sku, "design_name": l.design_name, "color": l.color, "size": l.size,
        "qty": l.qty, "unit_price": float(l.unit_price or 0), "line_total": float(l.line_total or 0),
    } for l in lines]
    return out


class ConvertIn(BaseModel):
    store_id: Optional[str] = None  # target fulfilling store; if omitted, auto-pick a store with stock


@router.post("/marketplace/orders/{order_id}/convert-to-ship-request")
def convert_to_ship_request(order_id: int, body: ConvertIn, db: Session = Depends(get_db),
                            user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Marketplace order not found")
    if o.status not in ("NEW", "PROCESSING"):
        raise HTTPException(400, f"Order is {o.status}")
    lines = db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).all()
    if not lines:
        raise HTTPException(400, "No lines in order")

    # choose store: explicit, or first store that has IN_STOCK for the first line's SKU
    store_id = body.store_id
    if not store_id:
        sku0 = lines[0].sku
        fg = db.query(MasterFG).filter(MasterFG.business_id == business_id, MasterFG.fg_code == sku0).first() if sku0 else None
        if fg:
            u = db.query(FGUnit).filter(
                FGUnit.business_id == business_id, FGUnit.master_fg_id == str(fg.id),
                FGUnit.status == "IN_STOCK", FGUnit.store_id.isnot(None),
            ).first()
            if u:
                store_id = u.store_id
    if not store_id:
        raise HTTPException(400, "No store with stock found — pass store_id explicitly")
    st = db.query(Store).filter(Store.id == store_id, Store.business_id == business_id).first()
    if not st:
        raise HTTPException(404, "Store not found")

    sr = ShipRequest(
        business_id=business_id, store_id=store_id, channel=o.channel,
        external_order_ref=o.external_order_id,
        customer_name=o.buyer_name, customer_phone=o.buyer_phone,
        customer_gstin=o.buyer_gstin, customer_state=o.buyer_state,
        status="OPEN", created_by=user.id,
    )
    db.add(sr); db.flush()
    o.status = "PROCESSING"
    o.processed_at = datetime.now()
    db.commit(); db.refresh(sr)
    return {"success": True, "ship_request_id": sr.id, "store_id": store_id, "status": o.status}


@router.post("/marketplace/orders/{order_id}/cancel")
def cancel_order(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Marketplace order not found")
    if o.status in ("FULFILLED", "CANCELLED"):
        raise HTTPException(400, f"Order is {o.status}")
    o.status = "CANCELLED"
    o.processed_at = datetime.now()
    db.commit()
    return {"success": True, "order_id": o.id, "status": o.status}
