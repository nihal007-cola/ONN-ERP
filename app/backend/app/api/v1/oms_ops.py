"""OMS-8/9/11 — Returns/RTO, payment reconciliation, analytics."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, Store
from ...models.pos import (
    MarketplaceOrder, MarketplaceOrderLine, InventoryReservation, OMSSettlement,
)
from ...security.auth import get_current_user, current_business_id
from ...models import User

router = APIRouter(prefix="/api/oms", tags=["OMS Ops"])


# ============ OMS-8 RETURNS / RTO ============
class ReturnIn(BaseModel):
    reason: Optional[str] = None
    action: str = "RESTOCK"   # RESTOCK | QUARANTINE | RTO
    barcodes: Optional[list[str]] = None


@router.post("/orders/{order_id}/return")
def oms_return(order_id: int, body: ReturnIn, db: Session = Depends(get_db),
               user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    """Channel return: mark order RETURNED, move its units back to stock (RESTOCK) or quarantine."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    if o.status not in ("SHIPPED", "DELIVERED"):
        raise HTTPException(400, f"Cannot return from status {o.status}")
    action = (body.action or "RESTOCK").upper()
    if action not in ("RESTOCK", "QUARANTINE", "RTO"):
        raise HTTPException(400, "action must be RESTOCK|QUARANTINE|RTO")
    # find the units that shipped for this order (reservations CONSUMED)
    res = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id,
        InventoryReservation.reference_type == "OMS",
        InventoryReservation.reference_id == str(o.id),
        InventoryReservation.status == "CONSUMED",
    ).all()
    barcodes = body.barcodes or [r.barcode for r in res]
    moved = 0
    for bc in barcodes:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == bc, FGUnit.business_id == business_id).first()
        if not u:
            continue
        if action == "RESTOCK":
            u.status = "IN_STOCK"
        elif action == "QUARANTINE":
            u.status = "RETURNED"
        elif action == "RTO":
            u.status = "IN_STOCK"   # RTO usually returns to origin stock
        moved += 1
    o.status = "RETURNED" if action != "RTO" else "RTO"
    o.payment_status = "REFUNDED" if action == "RESTOCK" else o.payment_status
    db.commit()
    return {"success": True, "order_id": o.id, "status": o.status, "action": action,
            "units_affected": moved, "reason": body.reason}


# ============ OMS-9 PAYMENT RECONCILIATION ============
class SettlementIn(BaseModel):
    order_id: Optional[int] = None
    channel: Optional[str] = None
    external_order_id: Optional[str] = None
    gross_amount: float = 0
    commission: float = 0
    shipping_fee: float = 0
    other_deductions: float = 0
    net_payout: float = 0
    payout_ref: Optional[str] = None
    payout_date: Optional[str] = None


def _ser_settlement(s: OMSSettlement) -> dict:
    return {
        "id": s.id, "order_id": s.order_id, "channel": s.channel,
        "external_order_id": s.external_order_id,
        "gross_amount": float(s.gross_amount or 0), "commission": float(s.commission or 0),
        "shipping_fee": float(s.shipping_fee or 0), "other_deductions": float(s.other_deductions or 0),
        "net_payout": float(s.net_payout or 0), "payout_ref": s.payout_ref,
        "payout_date": s.payout_date.isoformat() if s.payout_date else None,
        "reconciled": s.reconciled, "variance": float(s.variance or 0),
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.post("/settlements")
def create_settlement(body: SettlementIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = None
    if body.order_id:
        o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == body.order_id, MarketplaceOrder.business_id == business_id).first()
    elif body.channel and body.external_order_id:
        o = db.query(MarketplaceOrder).filter(
            MarketplaceOrder.business_id == business_id, MarketplaceOrder.channel == body.channel.upper(),
            MarketplaceOrder.external_order_id == body.external_order_id,
        ).first()
    expected_net = round(body.gross_amount - body.commission - body.shipping_fee - body.other_deductions, 2)
    variance = round(body.net_payout - expected_net, 2)
    s = OMSSettlement(
        business_id=business_id, order_id=(o.id if o else body.order_id),
        channel=(body.channel or (o.channel if o else None)),
        external_order_id=(body.external_order_id or (o.external_order_id if o else None)),
        gross_amount=body.gross_amount, commission=body.commission, shipping_fee=body.shipping_fee,
        other_deductions=body.other_deductions, net_payout=body.net_payout,
        payout_ref=body.payout_ref,
        payout_date=datetime.fromisoformat(body.payout_date) if body.payout_date else None,
        reconciled=(abs(variance) < 0.01), variance=variance,
    )
    db.add(s); db.flush()
    if o:
        o.payment_status = "SETTLED"
    db.commit(); db.refresh(s)
    return {"success": True, "settlement": _ser_settlement(s)}


@router.get("/settlements")
def list_settlements(channel: Optional[str] = None, reconciled: Optional[bool] = None,
                     db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(OMSSettlement).filter(OMSSettlement.business_id == business_id)
    if channel: q = q.filter(OMSSettlement.channel == channel.upper())
    if reconciled is not None: q = q.filter(OMSSettlement.reconciled == reconciled)
    rows = q.order_by(OMSSettlement.id.desc()).limit(200).all()
    return [_ser_settlement(s) for s in rows]


@router.get("/reconciliation/summary")
def reconciliation_summary(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(OMSSettlement).filter(OMSSettlement.business_id == business_id).all()
    by_channel = {}
    for s in rows:
        ch = s.channel or "OTHER"
        c = by_channel.setdefault(ch, {"channel": ch, "count": 0, "gross": 0.0, "commission": 0.0,
                                       "shipping": 0.0, "deductions": 0.0, "net_payout": 0.0,
                                       "variance": 0.0, "unreconciled": 0})
        c["count"] += 1
        c["gross"] += float(s.gross_amount or 0); c["commission"] += float(s.commission or 0)
        c["shipping"] += float(s.shipping_fee or 0); c["deductions"] += float(s.other_deductions or 0)
        c["net_payout"] += float(s.net_payout or 0); c["variance"] += float(s.variance or 0)
        if not s.reconciled: c["unreconciled"] += 1
    return {"by_channel": list(by_channel.values()),
            "total_settlements": len(rows)}


# ============ OMS-11 ANALYTICS ============
@router.get("/analytics/overview")
def analytics_overview(date_from: Optional[str] = None, date_to: Optional[str] = None,
                       db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(MarketplaceOrder).filter(MarketplaceOrder.business_id == business_id)
    if date_from: q = q.filter(MarketplaceOrder.created_at >= datetime.fromisoformat(date_from))
    if date_to: q = q.filter(MarketplaceOrder.created_at <= datetime.fromisoformat(date_to))
    orders = q.all()
    by_channel = {}
    by_status = {}
    total_orders = len(orders)
    total_value = 0.0
    for o in orders:
        ch = o.channel or "OTHER"
        c = by_channel.setdefault(ch, {"channel": ch, "orders": 0, "value": 0.0, "shipped": 0, "returned": 0})
        c["orders"] += 1
        c["value"] += float(o.total_amount or 0)
        if o.status in ("SHIPPED", "DELIVERED"): c["shipped"] += 1
        if o.status in ("RETURNED", "RTO"): c["returned"] += 1
        by_status[o.status] = by_status.get(o.status, 0) + 1
        total_value += float(o.total_amount or 0)

    # SLA: unfulfilled (NEW/CONFIRMED/ALLOCATED) older than 24h
    cutoff = datetime.now() - timedelta(hours=24)
    sla_breach = sum(1 for o in orders if o.status in ("NEW", "CONFIRMED", "ALLOCATED") and o.created_at and o.created_at < cutoff)
    pending_fulfil = sum(1 for o in orders if o.status in ("NEW", "CONFIRMED", "ALLOCATED", "PICKED", "PACKED"))
    shipped = sum(1 for o in orders if o.status in ("SHIPPED", "DELIVERED"))
    returned = sum(1 for o in orders if o.status in ("RETURNED", "RTO"))
    fill_rate = round((shipped / (shipped + pending_fulfil)) * 100, 2) if (shipped + pending_fulfil) else 0.0
    return {
        "total_orders": total_orders, "total_value": round(total_value, 2),
        "shipped": shipped, "pending_fulfil": pending_fulfil, "returned": returned,
        "fill_rate_pct": fill_rate, "sla_breach_24h": sla_breach,
        "by_channel": list(by_channel.values()), "by_status": by_status,
    }


@router.get("/analytics/returns")
def analytics_returns(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.business_id == business_id,
        MarketplaceOrder.status.in_(["RETURNED", "RTO"]),
    ).all()
    by_channel = {}
    for o in rows:
        ch = o.channel or "OTHER"
        by_channel[ch] = by_channel.get(ch, 0) + 1
    return {"total_returns": len(rows), "by_channel": [{"channel": k, "count": v} for k, v in by_channel.items()]}


@router.get("/analytics/unfulfilled")
def analytics_unfulfilled(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.business_id == business_id,
        MarketplaceOrder.status.in_(["NEW", "CONFIRMED", "ALLOCATED", "PICKED", "PACKED"]),
    ).order_by(MarketplaceOrder.created_at.asc()).limit(500).all()
    now = datetime.now()
    out = []
    for o in rows:
        age_h = round((now - o.created_at).total_seconds() / 3600, 1) if o.created_at else None
        out.append({"id": o.id, "channel": o.channel, "external_order_id": o.external_order_id,
                    "status": o.status, "age_hours": age_h})
    return {"count": len(out), "orders": out}
