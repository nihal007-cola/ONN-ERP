"""Phase 6 — WMS bin-level master (store -> rack -> bin) + assign units to bins."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, Store, User
from ...models.pos import BinLocation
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
