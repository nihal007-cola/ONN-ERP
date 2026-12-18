"""Phase 6 — WMS bin-level master (store -> rack -> bin) + assign units to bins."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, Store, User
from ...models.pos import BinLocation, InventoryReservation, CycleCount, CycleCountLine
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["WMS Bins"])


class BinIn(BaseModel):
    store_id: str
    rack_code: str
    bin_code: Optional[str] = None
    zone: Optional[str] = None


def _label(rack: str, bin_code: Optional[str]) -> str:
    r = (rack or "").strip().upper()
    b = (bin_code or "").strip().upper()
    return f"{r}-{b}" if b else r


def _serialize(b: BinLocation, unit_count: Optional[int] = None) -> dict:
    out = {
        "id": b.id, "store_id": b.store_id, "rack_code": b.rack_code,
        "bin_code": b.bin_code, "label": b.label, "zone": b.zone,
        "is_active": b.is_active,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }
    if unit_count is not None:
        out["unit_count"] = unit_count
    return out


@router.get("/bins")
def list_bins(
    store_id: Optional[str] = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(BinLocation).filter(BinLocation.business_id == business_id)
    if store_id:
        q = q.filter(BinLocation.store_id == store_id)
    if not include_inactive:
        q = q.filter(BinLocation.is_active == True)  # noqa: E712
    rows = q.order_by(BinLocation.store_id, BinLocation.label).all()
    # live unit counts (IN_STOCK units tagged with bin_location == label, at store)
    out = []
    for b in rows:
        cnt = db.query(FGUnit).filter(
            FGUnit.business_id == business_id, FGUnit.store_id == b.store_id,
            FGUnit.bin_location == b.label, FGUnit.status == "IN_STOCK",
        ).count()
        out.append(_serialize(b, unit_count=cnt))
    return out


@router.post("/bins")
def create_bin(body: BinIn, db: Session = Depends(get_db),
               user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    if not body.rack_code or not body.rack_code.strip():
        raise HTTPException(400, "rack_code required")
    st = db.query(Store).filter(Store.id == body.store_id, Store.business_id == business_id).first()
    if not st:
        raise HTTPException(404, "Store not found")
    label = _label(body.rack_code, body.bin_code)
    existing = db.query(BinLocation).filter(
        BinLocation.store_id == body.store_id, BinLocation.label == label,
    ).first()
    if existing:
        raise HTTPException(400, f"Bin '{label}' already exists at store {body.store_id}")
    b = BinLocation(
        business_id=business_id, store_id=body.store_id,
        rack_code=body.rack_code.strip().upper(),
        bin_code=(body.bin_code or "").strip().upper() or None,
        label=label, zone=body.zone, is_active=True,
    )
    db.add(b); db.commit(); db.refresh(b)
    return {"success": True, "bin": _serialize(b, unit_count=0)}


@router.patch("/bins/{bin_id}")
def update_bin(bin_id: int, body: dict, db: Session = Depends(get_db),
               business_id: str = Depends(current_business_id)):
    b = db.query(BinLocation).filter(BinLocation.id == bin_id, BinLocation.business_id == business_id).first()
    if not b:
        raise HTTPException(404, "Bin not found")
    if "zone" in body:
        b.zone = body["zone"]
    if "is_active" in body:
        b.is_active = bool(body["is_active"])
    db.commit(); db.refresh(b)
    return {"success": True, "bin": _serialize(b)}


@router.delete("/bins/{bin_id}")
def delete_bin(bin_id: int, db: Session = Depends(get_db),
               business_id: str = Depends(current_business_id)):
    b = db.query(BinLocation).filter(BinLocation.id == bin_id, BinLocation.business_id == business_id).first()
    if not b:
        raise HTTPException(404, "Bin not found")
    cnt = db.query(FGUnit).filter(
        FGUnit.business_id == business_id, FGUnit.store_id == b.store_id,
        FGUnit.bin_location == b.label, FGUnit.status == "IN_STOCK",
    ).count()
    if cnt > 0:
        # soft-deactivate rather than orphan stock
        b.is_active = False
        db.commit()
        return {"success": True, "bin_id": b.id, "deactivated": True, "unit_count": cnt}
    db.delete(b); db.commit()
    return {"success": True, "bin_id": bin_id, "deleted": True}


class AssignIn(BaseModel):
    barcodes: list[str]
    bin_label: str
    store_id: Optional[str] = None  # optional guard


@router.post("/bins/assign")
def assign_units_to_bin(body: AssignIn, db: Session = Depends(get_db),
                        business_id: str = Depends(current_business_id)):
    if not body.barcodes:
        raise HTTPException(400, "barcodes required")
    updated = 0
    missing = []
    for bc in body.barcodes:
        u = db.query(FGUnit).filter(
            FGUnit.barcode_id == bc, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK",
        ).first()
        if not u:
            missing.append(bc)
            continue
        if body.store_id and u.store_id != body.store_id:
            missing.append(bc)
            continue
        u.bin_location = body.bin_label
        updated += 1
    db.commit()
    return {"success": True, "updated": updated, "missing": missing, "bin_label": body.bin_label}


@router.get("/bins/{bin_id}/units")
def bin_units(bin_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    b = db.query(BinLocation).filter(BinLocation.id == bin_id, BinLocation.business_id == business_id).first()
    if not b:
        raise HTTPException(404, "Bin not found")
    units = db.query(FGUnit).filter(
        FGUnit.business_id == business_id, FGUnit.store_id == b.store_id,
        FGUnit.bin_location == b.label, FGUnit.status == "IN_STOCK",
    ).order_by(FGUnit.barcode_id).all()
    return {
        "bin": _serialize(b, unit_count=len(units)),
        "units": [{
            "barcode_id": u.barcode_id, "store_id": u.store_id,
            "master_fg_id": u.master_fg_id, "size": getattr(u, "size", None),
            "status": u.status,
        } for u in units],
    }


# ============== WMS6.2 — RESERVATIONS ==============
from datetime import datetime

class ReserveIn(BaseModel):
    store_id: str
    barcodes: list[str]
    reference_type: str = "ORDER"  # ORDER | B2B_DISPATCH | TRANSFER
    reference_id: Optional[str] = None


@router.post("/wms/reservations")
def reserve_units(body: ReserveIn, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    if not body.barcodes:
        raise HTTPException(400, "barcodes required")
    reserved, skipped = [], []
    for bc in body.barcodes:
        u = db.query(FGUnit).filter(
            FGUnit.barcode_id == bc, FGUnit.business_id == business_id,
            FGUnit.status == "IN_STOCK", FGUnit.store_id == body.store_id,
        ).first()
        if not u:
            skipped.append({"barcode": bc, "reason": "not IN_STOCK at store"})
            continue
        existing = db.query(InventoryReservation).filter(
            InventoryReservation.barcode == bc, InventoryReservation.status == "ACTIVE",
        ).first()
        if existing:
            skipped.append({"barcode": bc, "reason": "already reserved"})
            continue
        r = InventoryReservation(
            business_id=business_id, store_id=body.store_id, barcode=bc,
            reference_type=(body.reference_type or "ORDER").upper(),
            reference_id=body.reference_id, status="ACTIVE", reserved_by=user.id,
        )
        db.add(r)
        u.status = "RESERVED"
        reserved.append(bc)
    db.commit()
    return {"success": True, "reserved": reserved, "skipped": skipped}


@router.get("/wms/reservations")
def list_reservations(
    status: Optional[str] = None,
    store_id: Optional[str] = None,
    reference_type: Optional[str] = None,
    reference_id: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(InventoryReservation).filter(InventoryReservation.business_id == business_id)
    if status:
        q = q.filter(InventoryReservation.status == status)
    if store_id:
        q = q.filter(InventoryReservation.store_id == store_id)
    if reference_type:
        q = q.filter(InventoryReservation.reference_type == reference_type)
    if reference_id:
        q = q.filter(InventoryReservation.reference_id == reference_id)
    rows = q.order_by(InventoryReservation.id.desc()).limit(500).all()
    return [{
        "id": r.id, "store_id": r.store_id, "barcode": r.barcode,
        "reference_type": r.reference_type, "reference_id": r.reference_id,
        "status": r.status, "picked_at": r.picked_at.isoformat() if r.picked_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "released_at": r.released_at.isoformat() if r.released_at else None,
    } for r in rows]


@router.post("/wms/reservations/{res_id}/release")
def release_reservation(res_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(InventoryReservation).filter(
        InventoryReservation.id == res_id, InventoryReservation.business_id == business_id,
    ).first()
    if not r:
        raise HTTPException(404, "Reservation not found")
    if r.status != "ACTIVE":
        raise HTTPException(400, f"Reservation is {r.status}")
    r.status = "RELEASED"
    r.released_at = datetime.now()
    u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
    if u and u.status == "RESERVED":
        u.status = "IN_STOCK"
    db.commit()
    return {"success": True, "reservation_id": r.id, "status": r.status}


# ============== WMS6.2 — PICK LIST ==============
class PickListIn(BaseModel):
    store_id: str
    reference_type: str = "ORDER"
    reference_id: Optional[str] = None


@router.post("/wms/pick-list")
def build_pick_list(body: PickListIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Group ACTIVE reservations for a reference into a bin-wise pick list."""
    q = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id,
        InventoryReservation.store_id == body.store_id,
        InventoryReservation.status == "ACTIVE",
        InventoryReservation.reference_type == (body.reference_type or "ORDER").upper(),
    )
    if body.reference_id:
        q = q.filter(InventoryReservation.reference_id == body.reference_id)
    rows = q.all()
    by_bin = {}
    for r in rows:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
        bl = (getattr(u, "bin_location", None) if u else None) or "UNBINNED"
        by_bin.setdefault(bl, []).append({
            "reservation_id": r.id, "barcode": r.barcode,
            "master_fg_id": (u.master_fg_id if u else None),
            "size": (getattr(u, "size", None) if u else None),
            "picked": r.picked_at is not None,
        })
    return {
        "store_id": body.store_id, "reference_type": (body.reference_type or "ORDER").upper(),
        "reference_id": body.reference_id,
        "total": len(rows),
        "bins": [{"bin_label": k, "count": len(v), "units": v} for k, v in by_bin.items()],
    }


class PickConfirmIn(BaseModel):
    reservation_ids: list[int]


@router.post("/wms/pick-list/confirm")
def confirm_pick(body: PickConfirmIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    if not body.reservation_ids:
        raise HTTPException(400, "reservation_ids required")
    picked = []
    for rid in body.reservation_ids:
        r = db.query(InventoryReservation).filter(
            InventoryReservation.id == rid, InventoryReservation.business_id == business_id,
        ).first()
        if not r or r.status != "ACTIVE":
            continue
        r.picked_at = datetime.now()
        picked.append(rid)
    db.commit()
    return {"success": True, "picked_reservation_ids": picked}


# ============== WMS6.2 — CYCLE COUNT ==============
class CycleCountIn(BaseModel):
    store_id: str
    bin_label: Optional[str] = None  # NULL = whole store


@router.post("/wms/cycle-counts")
def start_cycle_count(body: CycleCountIn, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    q = db.query(FGUnit).filter(
        FGUnit.business_id == business_id, FGUnit.store_id == body.store_id, FGUnit.status == "IN_STOCK",
    )
    if body.bin_label:
        q = q.filter(FGUnit.bin_location == body.bin_label)
    units = q.all()
    cc = CycleCount(
        business_id=business_id, store_id=body.store_id, bin_label=body.bin_label,
        status="OPEN", expected_total=len(units), counted_by=user.id,
    )
    db.add(cc); db.flush()
    for u in units:
        db.add(CycleCountLine(
            cycle_count_id=cc.id, barcode=u.barcode_id, expected=1, counted=0, variance=0,
        ))
    db.commit(); db.refresh(cc)
    return {"success": True, "cycle_count_id": cc.id, "expected_total": len(units)}


class CycleCountSubmitIn(BaseModel):
    counted_barcodes: list[str]  # barcodes physically found


@router.post("/wms/cycle-counts/{cc_id}/submit")
def submit_cycle_count(cc_id: int, body: CycleCountSubmitIn, db: Session = Depends(get_db),
                       business_id: str = Depends(current_business_id)):
    cc = db.query(CycleCount).filter(CycleCount.id == cc_id, CycleCount.business_id == business_id).first()
    if not cc:
        raise HTTPException(404, "Cycle count not found")
    if cc.status != "OPEN":
        raise HTTPException(400, f"Cycle count is {cc.status}")
    found = set(body.counted_barcodes or [])
    lines = db.query(CycleCountLine).filter(CycleCountLine.cycle_count_id == cc.id).all()
    counted_total = 0
    variance_total = 0
    for l in lines:
        l.counted = 1 if l.barcode in found else 0
        l.variance = (l.counted or 0) - (l.expected or 0)
        counted_total += l.counted
        variance_total += l.variance
    # extra barcodes not in the expected set = unexpected stock
    expected_bcs = {l.barcode for l in lines}
    extras = [bc for bc in found if bc not in expected_bcs]
    cc.counted_total = counted_total
    cc.variance_total = variance_total
    cc.status = "SUBMITTED"
    cc.submitted_at = datetime.now()
    db.commit()
    return {
        "success": True, "cycle_count_id": cc.id, "status": cc.status,
        "expected_total": cc.expected_total, "counted_total": counted_total,
        "variance_total": variance_total, "extras": extras,
    }


@router.get("/wms/cycle-counts")
def list_cycle_counts(status: Optional[str] = None, store_id: Optional[str] = None,
                      db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(CycleCount).filter(CycleCount.business_id == business_id)
    if status:
        q = q.filter(CycleCount.status == status)
    if store_id:
        q = q.filter(CycleCount.store_id == store_id)
    rows = q.order_by(CycleCount.id.desc()).limit(200).all()
    return [{
        "id": c.id, "store_id": c.store_id, "bin_label": c.bin_label, "status": c.status,
        "expected_total": c.expected_total, "counted_total": c.counted_total,
        "variance_total": c.variance_total,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "submitted_at": c.submitted_at.isoformat() if c.submitted_at else None,
    } for c in rows]


@router.get("/wms/cycle-counts/{cc_id}")
def get_cycle_count(cc_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    cc = db.query(CycleCount).filter(CycleCount.id == cc_id, CycleCount.business_id == business_id).first()
    if not cc:
        raise HTTPException(404, "Cycle count not found")
    lines = db.query(CycleCountLine).filter(CycleCountLine.cycle_count_id == cc.id).all()
    return {
        "id": cc.id, "store_id": cc.store_id, "bin_label": cc.bin_label, "status": cc.status,
        "expected_total": cc.expected_total, "counted_total": cc.counted_total,
        "variance_total": cc.variance_total,
        "lines": [{"barcode": l.barcode, "expected": l.expected, "counted": l.counted, "variance": l.variance} for l in lines],
    }
