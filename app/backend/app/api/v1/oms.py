"""OMS-1 — Omnichannel Order Management: order pool + statuses + manual intake + order-level code.

Builds on marketplace_orders (the generic intake inbox). Adds the OMS order
pool, status machine, manual order create, order-level barcode/QR, and detail.
"""
from __future__ import annotations

import io
import json
from datetime import datetime
from typing import Optional

import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, User
from ...models.pos import MarketplaceOrder, MarketplaceOrderLine
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api/oms", tags=["OMS Orders"])

OMS_STATUSES = ["NEW", "CONFIRMED", "ALLOCATED", "PICKED", "PACKED", "SHIPPED", "DELIVERED", "CANCELLED", "RETURNED", "RTO"]
OMS_CHANNELS = {"AMAZON", "FLIPKART", "MYNTRA", "AJIO", "NYKAA", "MEESHO", "JIOMART", "SNAPDEAL", "PAYTM", "TATACLIQ", "LIMEROAD", "PEPPERFRY", "SHOPCLUES", "SHOPIFY", "OWN_WEBSITE", "MANUAL", "OTHER"}


class OMSLineIn(BaseModel):
    sku: Optional[str] = None
    design_name: Optional[str] = None
    color: Optional[str] = None
    size: Optional[str] = None
    qty: int = 1
    unit_price: float = 0


class OMSOrderIn(BaseModel):
    channel: str = "MANUAL"
    external_order_id: Optional[str] = None
    external_order_date: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_phone: Optional[str] = None
    buyer_email: Optional[str] = None
    shipping_address: Optional[str] = None
    buyer_state: Optional[str] = None
    buyer_gstin: Optional[str] = None
    total_amount: float = 0
    channel_charges: float = 0
    lines: list[OMSLineIn] = []
    raw_payload: Optional[dict] = None


def _gen_order_code(o: MarketplaceOrder) -> tuple[str, str]:
    """Order-level scannable ref: '{channel}:{external_order_id}' (fallback order id)."""
    ext = o.external_order_id or f"ORD-{o.id}"
    barcode_val = f"{o.channel}:{ext}"
    return barcode_val, barcode_val


def _ensure_order_code(o: MarketplaceOrder) -> MarketplaceOrder:
    if not o.order_barcode:
        bc, qr = _gen_order_code(o)
        o.order_barcode = bc
        o.order_qr = qr
    return o


def _ser(o: MarketplaceOrder, with_lines: bool = False) -> dict:
    out = {
        "id": o.id, "channel": o.channel, "external_order_id": o.external_order_id,
        "external_order_date": o.external_order_date.isoformat() if o.external_order_date else None,
        "buyer_name": o.buyer_name, "buyer_phone": o.buyer_phone, "buyer_email": o.buyer_email,
        "shipping_address": o.shipping_address, "buyer_state": o.buyer_state, "buyer_gstin": o.buyer_gstin,
        "total_amount": float(o.total_amount or 0), "channel_charges": float(o.channel_charges or 0),
        "status": o.status, "payment_status": o.payment_status,
        "order_barcode": o.order_barcode, "order_qr": o.order_qr,
        "awb": o.awb, "courier_name": o.courier_name,
        "allocated_store_id": o.allocated_store_id,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "processed_at": o.processed_at.isoformat() if o.processed_at else None,
    }
    return out


@router.post("/orders")
def create_oms_order(body: OMSOrderIn, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    channel = (body.channel or "MANUAL").upper()
    if channel not in OMS_CHANNELS:
        raise HTTPException(400, f"channel must be one of {sorted(OMS_CHANNELS)}")
    ext = (body.external_order_id or "").strip()
    if not ext:
        # auto-generate a manual order ref
        ext = f"MAN-{datetime.now().strftime('%y%m%d%H%M%S')}"
    existing = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.business_id == business_id,
        MarketplaceOrder.channel == channel,
        MarketplaceOrder.external_order_id == ext,
    ).first()
    if existing:
        raise HTTPException(409, f"Order {channel}:{ext} already exists (id={existing.id})")
    o = MarketplaceOrder(
        business_id=business_id, channel=channel, external_order_id=ext,
        external_order_date=datetime.fromisoformat(body.external_order_date) if body.external_order_date else None,
        buyer_name=body.buyer_name, buyer_phone=body.buyer_phone, buyer_email=body.buyer_email,
        shipping_address=body.shipping_address, buyer_state=body.buyer_state, buyer_gstin=body.buyer_gstin,
        total_amount=body.total_amount, channel_charges=body.channel_charges,
        status="NEW", payment_status="PENDING",
        raw_payload=json.dumps(body.raw_payload or {}, separators=(",", ":")),
    )
    db.add(o); db.flush()
    _ensure_order_code(o)
    for ln in body.lines:
        db.add(MarketplaceOrderLine(
            order_id=o.id, sku=ln.sku, design_name=ln.design_name, color=ln.color,
            size=ln.size, qty=ln.qty, unit_price=ln.unit_price, line_total=round(ln.qty * ln.unit_price, 2),
        ))
    db.commit(); db.refresh(o)
    return {"success": True, "order": _ser(o)}


@router.get("/orders")
def list_oms_orders(
    channel: Optional[str] = None, status: Optional[str] = None,
    payment_status: Optional[str] = None, allocated_store_id: Optional[str] = None,
    date_from: Optional[str] = None, date_to: Optional[str] = None,
    limit: int = 100, offset: int = 0,
    db: Session = Depends(get_db), business_id: str = Depends(current_business_id),
):
    q = db.query(MarketplaceOrder).filter(MarketplaceOrder.business_id == business_id)
    if channel: q = q.filter(MarketplaceOrder.channel == channel.upper())
    if status: q = q.filter(MarketplaceOrder.status == status.upper())
    if payment_status: q = q.filter(MarketplaceOrder.payment_status == payment_status.upper())
    if allocated_store_id: q = q.filter(MarketplaceOrder.allocated_store_id == allocated_store_id)
    if date_from: q = q.filter(MarketplaceOrder.created_at >= datetime.fromisoformat(date_from))
    if date_to: q = q.filter(MarketplaceOrder.created_at <= datetime.fromisoformat(date_to))
    total = q.count()
    rows = q.order_by(MarketplaceOrder.id.desc()).offset(max(offset, 0)).limit(min(max(limit, 1), 500)).all()
    for o in rows:
        _ensure_order_code(o)
    db.commit()
    return {"total": total, "limit": limit, "offset": offset, "orders": [_ser(o) for o in rows]}


@router.get("/orders/{order_id}")
def get_oms_order(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    _ensure_order_code(o); db.commit()
    lines = db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).all()
    out = _ser(o)
    out["lines"] = [{
        "sku": l.sku, "design_name": l.design_name, "color": l.color, "size": l.size,
        "qty": l.qty, "unit_price": float(l.unit_price or 0), "line_total": float(l.line_total or 0),
    } for l in lines]
    out["raw_payload"] = o.raw_payload
    return out


class StatusIn(BaseModel):
    status: str


@router.post("/orders/{order_id}/status")
def set_oms_status(order_id: int, body: StatusIn, db: Session = Depends(get_db),
                   business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    st = (body.status or "").upper()
    if st not in OMS_STATUSES:
        raise HTTPException(400, f"status must be one of {OMS_STATUSES}")
    o.status = st
    if st in ("SHIPPED", "DELIVERED"):
        o.processed_at = o.processed_at or datetime.now()
    db.commit()
    return {"success": True, "order_id": o.id, "status": o.status}


@router.get("/orders/{order_id}/order-qr.png")
def order_qr_png(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    _ensure_order_code(o); db.commit()
    img = qrcode.make(o.order_qr or o.order_barcode or str(o.id))
    buf = io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
    return StreamingResponse(buf, media_type="image/png", headers={"Content-Disposition": f'inline; filename="order-{o.id}-qr.png"'})
