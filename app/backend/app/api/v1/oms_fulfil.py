"""OMS-2 + OMS-3 — Routing + Allocation / Fulfilment.

- OMS-2: routing rules CRUD + rule-based store selection (channel/pincode/state/
  store-type priority, buffer stock, split allowed).
- OMS-3: allocate fg_units (reserve by SKU/size from the chosen store, buffer
  aware), pick list by bin, pack, scan & pack verification, status transitions.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store, User
from ...models.pos import (
    MarketplaceOrder, MarketplaceOrderLine, OMSRoutingRule, InventoryReservation,
)
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api/oms", tags=["OMS Routing + Fulfilment"])

FULFIL_STATUSES = ["NEW", "CONFIRMED", "ALLOCATED", "PICKED", "PACKED", "SHIPPED", "DELIVERED"]


def _godown_ids(db: Session, business_id: str) -> list[str]:
    return [s.id for s in db.query(Store).filter(
        Store.business_id == business_id,
        Store.type.in_(["GODOWN", "WAREHOUSE"]),
    ).all()]


def _store_unit_filter(db: Session, business_id: str, store_id: str):
    """Return a filter list for FGUnit.store_id matching this store:
    a godown store also matches store_id IS NULL (legacy godown units)."""
    if store_id in _godown_ids(db, business_id):
        return [FGUnit.store_id == store_id]  # godown primary
    return [FGUnit.store_id == store_id]


# ============ OMS-2 ROUTING RULES ============
class RouteRuleIn(BaseModel):
    name: str
    priority: int = 100
    channel: Optional[str] = None
    pincode_prefix: Optional[str] = None
    state: Optional[str] = None
    prefer_store_type: Optional[str] = None  # RETAIL | WAREHOUSE | GODOWN
    prefer_store_id: Optional[str] = None
    fallback_store_id: Optional[str] = None
    allow_split: bool = True
    buffer_stock: int = 0
    is_active: bool = True


def _rule_dict(r: OMSRoutingRule) -> dict:
    return {
        "id": r.id, "name": r.name, "priority": r.priority, "channel": r.channel,
        "pincode_prefix": r.pincode_prefix, "state": r.state,
        "prefer_store_type": r.prefer_store_type, "prefer_store_id": r.prefer_store_id,
        "fallback_store_id": r.fallback_store_id, "allow_split": r.allow_split,
        "buffer_stock": r.buffer_stock, "is_active": r.is_active,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/routing-rules")
def list_routing_rules(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(OMSRoutingRule).filter(OMSRoutingRule.business_id == business_id).order_by(OMSRoutingRule.priority.asc(), OMSRoutingRule.id.asc()).all()
    return [_rule_dict(r) for r in rows]


@router.post("/routing-rules")
def create_routing_rule(body: RouteRuleIn, db: Session = Depends(get_db),
                        business_id: str = Depends(current_business_id)):
    if body.prefer_store_type and body.prefer_store_type.upper() not in ("RETAIL", "WAREHOUSE", "GODOWN"):
        raise HTTPException(400, "prefer_store_type must be RETAIL|WAREHOUSE|GODOWN")
    r = OMSRoutingRule(
        business_id=business_id, name=body.name, priority=body.priority,
        channel=(body.channel or "").upper() or None, pincode_prefix=body.pincode_prefix,
        state=body.state, prefer_store_type=(body.prefer_store_type or "").upper() or None,
        prefer_store_id=body.prefer_store_id, fallback_store_id=body.fallback_store_id,
        allow_split=body.allow_split, buffer_stock=body.buffer_stock, is_active=body.is_active,
    )
    db.add(r); db.commit(); db.refresh(r)
    return {"success": True, "rule": _rule_dict(r)}


@router.put("/routing-rules/{rule_id}")
def update_routing_rule(rule_id: int, body: RouteRuleIn, db: Session = Depends(get_db),
                        business_id: str = Depends(current_business_id)):
    r = db.query(OMSRoutingRule).filter(OMSRoutingRule.id == rule_id, OMSRoutingRule.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Rule not found")
    r.name = body.name; r.priority = body.priority; r.channel = (body.channel or "").upper() or None
    r.pincode_prefix = body.pincode_prefix; r.state = body.state
    r.prefer_store_type = (body.prefer_store_type or "").upper() or None
    r.prefer_store_id = body.prefer_store_id; r.fallback_store_id = body.fallback_store_id
    r.allow_split = body.allow_split; r.buffer_stock = body.buffer_stock; r.is_active = body.is_active
    db.commit()
    return {"success": True, "rule": _rule_dict(r)}


@router.delete("/routing-rules/{rule_id}")
def delete_routing_rule(rule_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(OMSRoutingRule).filter(OMSRoutingRule.id == rule_id, OMSRoutingRule.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Rule not found")
    db.delete(r); db.commit()
    return {"success": True, "deleted_id": rule_id}


def _match_rule(r: OMSRoutingRule, o: MarketplaceOrder, address: str) -> bool:
    if r.channel and r.channel.upper() != (o.channel or "").upper():
        return False
    if r.state and r.state.strip().lower() != (o.buyer_state or "").strip().lower():
        return False
    if r.pincode_prefix and not (address or "").strip().startswith(r.pincode_prefix):
        return False
    return True


def _pick_store_for_order(db: Session, business_id: str, o: MarketplaceOrder) -> Optional[tuple[str, OMSRoutingRule | None]]:
    """Return (store_id, rule) for fulfilling this order, or None if no stock."""
    address = o.shipping_address or ""
    rules = db.query(OMSRoutingRule).filter(
        OMSRoutingRule.business_id == business_id, OMSRoutingRule.is_active == True,  # noqa: E712
    ).order_by(OMSRoutingRule.priority.asc(), OMSRoutingRule.id.asc()).all()

    # candidate stores ordered by rule preference
    stores = db.query(Store).filter(Store.business_id == business_id, Store.is_active == True).all()  # noqa: E712
    store_by_id = {s.id: s for s in stores}

    godowns = set(_godown_ids(db, business_id))

    def store_has_stock(store_id: str, buffer: int) -> bool:
        # count IN_STOCK units at this store; godown also counts legacy store_id NULL units
        q = db.query(FGUnit).filter(
            FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK",
        )
        if store_id in godowns:
            q = q.filter((FGUnit.store_id == store_id) | (FGUnit.store_id.is_(None)))
        else:
            q = q.filter(FGUnit.store_id == store_id)
        return q.count() > buffer

    for r in rules:
        if not _match_rule(r, o, address):
            continue
        # explicit prefer store
        if r.prefer_store_id and r.prefer_store_id in store_by_id and store_has_stock(r.prefer_store_id, r.buffer_stock):
            return r.prefer_store_id, r
        # prefer by store type
        if r.prefer_store_type:
            for s in stores:
                if (s.type or "").upper() == r.prefer_store_type and store_has_stock(s.id, r.buffer_stock):
                    return s.id, r
        # fallback store
        if r.fallback_store_id and r.fallback_store_id in store_by_id and store_has_stock(r.fallback_store_id, r.buffer_stock):
            return r.fallback_store_id, r
        # any store with stock (rule matched but no specific preference)
        for s in stores:
            if store_has_stock(s.id, r.buffer_stock):
                return s.id, r
    # no rule matched → any store with stock
    for s in stores:
        if store_has_stock(s.id, 0):
            return s.id, None
    return None


# ============ OMS-2 ROUTE ============
@router.post("/orders/{order_id}/route")
def route_order(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    picked = _pick_store_for_order(db, business_id, o)
    if not picked:
        raise HTTPException(400, "No store/warehouse with available stock to fulfil this order")
    store_id, rule = picked
    o.allocated_store_id = store_id
    if o.status in ("NEW",):
        o.status = "CONFIRMED"
    db.commit()
    st = db.query(Store).filter(Store.id == store_id).first()
    return {"success": True, "order_id": o.id, "allocated_store_id": store_id,
            "store_name": st.name if st else None, "rule": rule.name if rule else "fallback",
            "status": o.status}


# ============ OMS-3 ALLOCATE ============
@router.post("/orders/{order_id}/allocate")
def allocate_order(order_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    """Reserve fg_units for each order line at the allocated store (buffer-aware)."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    if o.status not in ("NEW", "CONFIRMED"):
        raise HTTPException(400, f"Cannot allocate from status {o.status}")

    store_id = o.allocated_store_id
    if not store_id:
        picked = _pick_store_for_order(db, business_id, o)
        if not picked:
            raise HTTPException(400, "No store with stock — route first / add stock")
        store_id, _rule = picked
        o.allocated_store_id = store_id

    # buffer from matching rule
    buffer = 0
    for r in db.query(OMSRoutingRule).filter(OMSRoutingRule.business_id == business_id, OMSRoutingRule.is_active == True).order_by(OMSRoutingRule.priority.asc()).all():  # noqa: E712
        if _match_rule(r, o, o.shipping_address or ""):
            buffer = r.buffer_stock or 0
            break

    lines = db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).all()
    if not lines:
        raise HTTPException(400, "Order has no lines")
    reserved = []
    shortfalls = []
    for ln in lines:
        need = int(ln.qty or 1)
        # locate master_fg by sku (fg_code), then available units at this store
        fgs = []
        if ln.sku:
            fgs = db.query(MasterFG).filter(MasterFG.business_id == business_id, MasterFG.fg_code == ln.sku).all()
        fg_ids = [str(f.id) for f in fgs]
        godowns = set(_godown_ids(db, business_id))
        q = db.query(FGUnit).filter(FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK")
        if store_id in godowns:
            q = q.filter((FGUnit.store_id == store_id) | (FGUnit.store_id.is_(None)))
        else:
            q = q.filter(FGUnit.store_id == store_id)
        if fg_ids:
            q = q.filter(FGUnit.master_fg_id.in_(fg_ids))
        if ln.size:
            q = q.filter(FGUnit.size == ln.size)
        units = q.order_by(FGUnit.id.asc()).all()
        # buffer-aware: leave `buffer` units in stock at this store for this SKU family
        available = max(0, len(units) - buffer)
        take = min(need, available)
        for u in units[:take]:
            # skip if already actively reserved
            existing = db.query(InventoryReservation).filter(
                InventoryReservation.barcode == u.barcode_id, InventoryReservation.status == "ACTIVE",
            ).first()
            if existing:
                continue
            db.add(InventoryReservation(
                business_id=business_id, store_id=store_id, barcode=u.barcode_id,
                reference_type="OMS", reference_id=str(o.id), status="ACTIVE", reserved_by=user.id,
            ))
            u.status = "RESERVED"
            if u.store_id is None:
                u.store_id = store_id
            reserved.append(u.barcode_id)
        if take < need:
            shortfalls.append({"sku": ln.sku, "size": ln.size, "need": need, "reserved": take})

    o.status = "ALLOCATED"
    db.commit()
    return {"success": True, "order_id": o.id, "store_id": store_id,
            "reserved_count": len(reserved), "reserved_barcodes": reserved,
            "shortfalls": shortfalls, "status": o.status}


# ============ OMS-3 PICK LIST + PACK + SCAN&PACK ============
@router.get("/orders/{order_id}/pick-list")
def order_pick_list(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    res = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id,
        InventoryReservation.reference_type == "OMS",
        InventoryReservation.reference_id == str(o.id),
        InventoryReservation.status == "ACTIVE",
    ).all()
    by_bin = {}
    for r in res:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
        binl = (getattr(u, "bin_location", None) if u else None) or "UNBINNED"
        by_bin.setdefault(binl, []).append({
            "reservation_id": r.id, "barcode": r.barcode,
            "size": (getattr(u, "size", None) if u else None),
            "picked": r.picked_at is not None,
        })
    return {"order_id": o.id, "store_id": o.allocated_store_id, "total": len(res),
            "bins": [{"bin_label": k, "count": len(v), "units": v} for k, v in by_bin.items()]}


class PickIn(BaseModel):
    barcodes: list[str]


@router.post("/orders/{order_id}/pick")
def order_pick(order_id: int, body: PickIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Mark picked units (scan-to-pick) — barcode-based."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    picked = []
    for bc in (body.barcodes or []):
        r = db.query(InventoryReservation).filter(
            InventoryReservation.business_id == business_id,
            InventoryReservation.reference_type == "OMS",
            InventoryReservation.reference_id == str(o.id),
            InventoryReservation.barcode == bc,
            InventoryReservation.status == "ACTIVE",
        ).first()
        if not r:
            continue
        r.picked_at = datetime.now()
        picked.append(bc)
    total = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id, InventoryReservation.reference_type == "OMS",
        InventoryReservation.reference_id == str(o.id), InventoryReservation.status == "ACTIVE",
    ).all()
    if total and all(r.picked_at for r in total):
        o.status = "PICKED"
    db.commit()
    return {"success": True, "order_id": o.id, "picked": picked, "status": o.status}


class ScanPackIn(BaseModel):
    barcodes: list[str]


@router.post("/orders/{order_id}/scan-pack")
def order_scan_pack(order_id: int, body: ScanPackIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Barcode-based scan & pack: verify scanned barcodes == reserved (picked) set."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    res = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id, InventoryReservation.reference_type == "OMS",
        InventoryReservation.reference_id == str(o.id), InventoryReservation.status == "ACTIVE",
    ).all()
    expected = {r.barcode for r in res}
    scanned = set(bc for bc in (body.barcodes or []) if bc)
    missing = sorted(expected - scanned)
    extra = sorted(scanned - expected)
    if missing or extra:
        raise HTTPException(400, {"missing": missing, "extra": extra, "message": "scan-pack mismatch"})
    # all reserved must be picked
    not_picked = [r.barcode for r in res if not r.picked_at]
    if not_picked:
        raise HTTPException(400, {"not_picked": not_picked, "message": "pick first"})
    o.status = "PACKED"
    db.commit()
    return {"success": True, "order_id": o.id, "status": o.status, "packed_count": len(scanned)}
