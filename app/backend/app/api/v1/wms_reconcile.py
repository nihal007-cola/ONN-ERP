"""WMS6.5 — Unified inventory + auto-reconcile inter-branch movements.

- GET  /api/wms/unified-inventory : per-SKU per-store breakdown from fg_units
                                    (optionally cross-checked against ERPNext Bin)
- GET  /api/wms/stale-transfers   : IN_TRANSIT stock_transfers older than N hours
- POST /api/wms/reconcile         : fix stale IN_TRANSIT transfers (opt-in) +
                                    report ERPNext Bin drift
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store
from ...models.pos import StockTransfer
from ...security.auth import current_business_id

router = APIRouter(prefix="/api", tags=["WMS Reconcile"])


@router.get("/wms/unified-inventory")
def unified_inventory(
    fg_code: Optional[str] = None,
    store_id: Optional[str] = None,
    check_erpnext: bool = False,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    """Unified stock view across stores (ONNerp truth from fg_units)."""
    # resolve fg_code -> master_fg ids
    fg_ids = None
    if fg_code:
        fgs = db.query(MasterFG).filter(MasterFG.business_id == business_id, MasterFG.fg_code == fg_code).all()
        fg_ids = [str(f.id) for f in fgs]

    q = db.query(FGUnit).filter(FGUnit.business_id == business_id)
    if fg_ids is not None:
        q = q.filter(FGUnit.master_fg_id.in_(fg_ids))
    if store_id:
        q = q.filter(FGUnit.store_id == store_id)
    units = q.all()

    # group: sku -> store -> status -> count
    fg_map = {}
    if units:
        mids = {u.master_fg_id for u in units if u.master_fg_id}
        for f in db.query(MasterFG).filter(MasterFG.id.in_([int(m) for m in mids if str(m).isdigit()])).all():
            fg_map[str(f.id)] = f
    store_map = {s.id: s for s in db.query(Store).filter(Store.business_id == business_id).all()}

    agg = {}
    for u in units:
        fg = fg_map.get(str(u.master_fg_id)) if u.master_fg_id else None
        sku = fg.fg_code if fg else "(unknown)"
        sid = u.store_id or "UNASSIGNED"
        key = (sku, sid)
        row = agg.setdefault(key, {"sku": sku, "store_id": u.store_id, "store_name": (store_map[u.store_id].name if u.store_id in store_map else "Master Godown"),
                                    "IN_STOCK": 0, "IN_TRANSIT": 0, "RESERVED": 0, "SOLD": 0, "RETURNED": 0, "total": 0})
        st = (u.status or "").upper()
        if st in row:
            row[st] += 1
        row["total"] += 1

    result = list(agg.values())
    out = {"sku_filter": fg_code, "store_filter": store_id, "rows": result}

    if check_erpnext and result:
        # cross-check ERPNext Bin for mapped warehouses (IN_STOCK only)
        try:
            from ...erpnext.client import erpnext_client
            wh_map = {}
            for sid, s in store_map.items():
                if getattr(s, "erpnext_warehouse", None):
                    wh_map[sid] = s.erpnext_warehouse
            mismatches = []
            for r in result:
                wh = wh_map.get(r["store_id"]) if r["store_id"] else None
                if not wh:
                    continue
                bins = asyncio.run(erpnext_client.get_list(
                    "Bin", fields=["actual_qty", "warehouse", "item_code"],
                    filters={"warehouse": wh, "item_code": r["sku"]}, limit=5,
                ))
                erp_qty = float(sum(float(b.get("actual_qty") or 0) for b in (bins or [])))
                if abs(erp_qty - r["IN_STOCK"]) > 1e-6:
                    mismatches.append({"sku": r["sku"], "store_id": r["store_id"], "warehouse": wh,
                                       "onn_in_stock": r["IN_STOCK"], "erpnext_bin_qty": erp_qty})
            out["erpnext_mismatches"] = mismatches
        except Exception as e:
            out["erpnext_check_error"] = str(e)[:200]
    return out


@router.get("/wms/stale-transfers")
def stale_transfers(hours: int = 24, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """IN_TRANSIT stock_transfers older than `hours` (never scanned in)."""
    cutoff = datetime.now() - timedelta(hours=hours)
    rows = db.query(StockTransfer).filter(
        StockTransfer.business_id == business_id,
        StockTransfer.status == "IN_TRANSIT",
        StockTransfer.scanned_out_at <= cutoff,
    ).order_by(StockTransfer.id.asc()).all()
    out = []
    for r in rows:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
        out.append({
            "transfer_id": r.id, "barcode": r.barcode,
            "from_store_id": r.from_store_id, "to_store_id": r.to_store_id,
            "scanned_out_at": r.scanned_out_at.isoformat() if r.scanned_out_at else None,
            "unit_status": u.status if u else None,
            "unit_store_id": u.store_id if u else None,
        })
    return {"hours": hours, "count": len(out), "stale": out}


class ReconcileIn(BaseModel):
    fix: bool = False  # if True, complete stale IN_TRANSIT transfers (auto-reconcile)


@router.post("/wms/reconcile")
def reconcile(body: ReconcileIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    cutoff = datetime.now() - timedelta(hours=24)
    stale = db.query(StockTransfer).filter(
        StockTransfer.business_id == business_id,
        StockTransfer.status == "IN_TRANSIT",
        StockTransfer.scanned_out_at <= cutoff,
    ).all()
    fixed = []
    for r in stale:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
        if not u or u.status != "IN_TRANSIT":
            continue
        if body.fix:
            # complete the transfer: unit at destination, IN_STOCK
            u.store_id = r.to_store_id
            u.status = "IN_STOCK"
            r.status = "COMPLETED"
            r.scanned_in_at = datetime.now()
            fixed.append({"transfer_id": r.id, "barcode": r.barcode, "to_store_id": r.to_store_id})
    if fixed:
        db.commit()
    return {
        "fix": body.fix,
        "stale_count": len(stale),
        "fixed_count": len(fixed),
        "fixed": fixed,
    }
