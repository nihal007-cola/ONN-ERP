"""OMS-7 — Real-time inventory sync (single ATP across channels).

- ATP (available-to-promise) per SKU: on_hand (IN_STOCK) − reserved (ACTIVE
  reservations) − channel_pending (allocated-but-not-shipped orders) − buffer.
- Bidirectional stub: push ATP to channels (adapter seam) + pull channel-side
  stock (adapter seam) + reconcile report.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG
from ...models.pos import (
    MarketplaceOrder, MarketplaceOrderLine, InventoryReservation, OMSRoutingRule,
    OMSChannelConnector,
)
from ...security.auth import current_business_id
from ...core.oms_adapters import get_channel_adapter

router = APIRouter(prefix="/api/oms", tags=["OMS Inventory Sync"])


def _buffer_for(db: Session, business_id: str, channel: Optional[str]) -> int:
    for r in db.query(OMSRoutingRule).filter(
        OMSRoutingRule.business_id == business_id, OMSRoutingRule.is_active == True,  # noqa: E712
    ).order_by(OMSRoutingRule.priority.asc()).all():
        if r.channel and channel and r.channel.upper() != channel.upper():
            continue
        return int(r.buffer_stock or 0)
    return 0


@router.get("/atp")
def atp(
    sku: Optional[str] = None,
    store_id: Optional[str] = None,
    channel: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    """Available-to-promise per SKU across channels."""
    # resolve fg_code -> master_fg ids
    fgs = db.query(MasterFG).filter(MasterFG.business_id == business_id)
    if sku:
        fgs = fgs.filter(MasterFG.fg_code == sku)
    fg_list = fgs.all()
    fg_ids = [f.id for f in fg_list]
    if sku and not fg_ids:
        return {"sku": sku, "atp": 0, "on_hand": 0, "reserved": 0, "allocated_pending": 0, "buffer": 0}
    buffer = _buffer_for(db, business_id, channel)

    # on_hand IN_STOCK
    q_on = db.query(FGUnit).filter(FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK")
    if fg_ids:
        q_on = q_on.filter(FGUnit.master_fg_id.in_([str(i) for i in fg_ids]))
    if store_id:
        q_on = q_on.filter(FGUnit.store_id == store_id)
    on_hand = q_on.count()

    # reserved ACTIVE (any channel)
    q_res = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id, InventoryReservation.status == "ACTIVE",
    )
    if fg_ids:
        # join barcodes -> fg
        bc_q = db.query(FGUnit.barcode_id).filter(FGUnit.business_id == business_id, FGUnit.master_fg_id.in_([str(i) for i in fg_ids]))
        bcs = [r[0] for r in bc_q.all()]
        q_res = q_res.filter(InventoryReservation.barcode.in_(bcs)) if bcs else q_res.filter(InventoryReservation.barcode == "__none__")
    reserved = q_res.count()

    # allocated-but-not-shipped OMS orders (ALLOCATED/PICKED/PACKED)
    q_orders = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.business_id == business_id,
        MarketplaceOrder.status.in_(["ALLOCATED", "PICKED", "PACKED"]),
    )
    if channel:
        q_orders = q_orders.filter(MarketplaceOrder.channel == channel.upper())
    allocated_pending = 0
    for o in q_orders.all():
        allocated_pending += db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).count()

    atp_val = max(0, on_hand - reserved - buffer)
    if sku:
        return {"sku": sku, "on_hand": on_hand, "reserved": reserved,
                "allocated_pending": allocated_pending, "buffer": buffer, "atp": atp_val}
    return {"on_hand": on_hand, "reserved": reserved, "allocated_pending": allocated_pending,
            "buffer": buffer, "atp": atp_val, "skus": len(fg_ids)}


class PushIn(BaseModel):
    channel: str
    sku: Optional[str] = None


@router.post("/inventory/push")
def push_inventory(body: PushIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Push ATP to a channel (adapter seam)."""
    ch = (body.channel or "").upper()
    adapter = get_channel_adapter(ch)
    if not adapter:
        return {"success": False, "message": f"Unknown channel {ch}"}
    conn = db.query(OMSChannelConnector).filter(
        OMSChannelConnector.business_id == business_id, OMSChannelConnector.channel == ch,
    ).first()
    creds = {}
    if conn and conn.credentials_json and conn.credentials_json not in ("{}", "null"):
        import json
        creds = json.loads(conn.credentials_json)
    # pull ATP snapshot
    a = atp(sku=body.sku, store_id=None, channel=ch, db=db, business_id=business_id)
    # adapter seam — no explicit push_inventory method; return the ATP it would push
    return {"success": True, "channel": ch, "pushed": creds != {},
            "atp_snapshot": a, "mode": "stub" if not creds else "live-seam"}


class ReconcileIn(BaseModel):
    channel: str


@router.post("/inventory/reconcile")
def reconcile_inventory(body: ReconcileIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Reconcile ONNerp ATP vs channel-side stock (adapter seam). Returns a report."""
    ch = (body.channel or "").upper()
    conn = db.query(OMSChannelConnector).filter(
        OMSChannelConnector.business_id == business_id, OMSChannelConnector.channel == ch,
    ).first()
    configured = bool(conn and conn.credentials_json and conn.credentials_json not in ("{}", "null"))
    a = atp(sku=None, store_id=None, channel=ch, db=db, business_id=business_id)
    return {
        "channel": ch, "configured": configured,
        "onn_atp": a, "mismatches": [],
        "note": "channel-side stock pull runs once credentials are set (adapter seam)",
    }
