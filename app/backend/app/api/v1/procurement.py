"""Procurement full-cycle APIs (Phase 3): Indent, rate contracts, landed cost, purchase returns, AP."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models.pos import (
    PurchaseIndent, PurchaseIndentLine, FGPurchaseOrder, FGPurchaseLine,
    VendorRateContract, LandedCost, PurchaseReturn, PurchaseReturnLine, AccountsPayable,
)
from ...models.master import MasterData, MasterFG
from ...security.auth import get_current_user, current_business_id
from ...models import User

router = APIRouter(prefix="/api/procurement", tags=["Procurement"])


# ============== PURCHASE INDENT ==============
class IndentLineIn(BaseModel):
    master_fg_id: Optional[str] = None
    item_code: Optional[str] = None
    item_name: Optional[str] = None
    qty: float = 0
    rate_estimate: float = 0
    remarks: Optional[str] = None


class IndentIn(BaseModel):
    requested_by: Optional[str] = None
    department: Optional[str] = None
    notes: Optional[str] = None
    lines: list[IndentLineIn]


@router.get("/indents")
def list_indents(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(PurchaseIndent).filter(PurchaseIndent.business_id == business_id).order_by(PurchaseIndent.id.desc()).limit(200).all()
    return [{
        "id": i.id, "indent_no": i.indent_no, "requested_by": i.requested_by, "department": i.department,
        "status": i.status, "po_id": i.po_id,
        "created_at": i.created_at.isoformat() if i.created_at else None,
    } for i in rows]


@router.post("/indents")
def create_indent(body: IndentIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    from ...core.docnum import next_doc_number
    if not body.lines:
        raise HTTPException(400, "No lines")
    indent_no = next_doc_number(db, business_id, "PO")  # reuse PO series prefix? use separate
    # use a dedicated INDENT-style number: simple fallback
    indent_no = f"IND/{indent_no.split('/')[-1]}" if indent_no else f"IND/{datetime.now().strftime('%Y%m%d%H%M%S')}"
    ind = PurchaseIndent(business_id=business_id, indent_no=indent_no,
                         requested_by=body.requested_by, department=body.department, notes=body.notes, status="OPEN")
    db.add(ind); db.flush()
    for l in body.lines:
        db.add(PurchaseIndentLine(indent_id=ind.id, master_fg_id=l.master_fg_id, item_code=l.item_code,
                                  item_name=l.item_name, qty=l.qty, rate_estimate=l.rate_estimate, remarks=l.remarks))
    db.commit(); db.refresh(ind)
    return {"success": True, "id": ind.id, "indent_no": ind.indent_no, "status": ind.status}


@router.post("/indents/{indent_id}/approve")
def approve_indent(indent_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user),
                   business_id: str = Depends(current_business_id)):
    ind = db.query(PurchaseIndent).filter(PurchaseIndent.id == indent_id, PurchaseIndent.business_id == business_id).first()
    if not ind:
        raise HTTPException(404, "Indent not found")
    if ind.status != "OPEN":
        raise HTTPException(400, f"Indent is {ind.status}")
    ind.status = "APPROVED"; ind.approved_by = user.email if hasattr(user, 'email') else str(user.id)
    ind.approved_at = datetime.now()
    db.commit()
    return {"success": True, "id": ind.id, "status": ind.status}


@router.post("/indents/{indent_id}/cancel")
def cancel_indent(indent_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    ind = db.query(PurchaseIndent).filter(PurchaseIndent.id == indent_id, PurchaseIndent.business_id == business_id).first()
    if not ind:
        raise HTTPException(404, "Indent not found")
    if ind.status == "CONVERTED":
        raise HTTPException(400, "Cannot cancel a converted indent")
    ind.status = "CANCELLED"
    db.commit()
    return {"success": True, "id": ind.id, "status": ind.status}


class ConvertPoIn(BaseModel):
    vendor_id: str


@router.post("/indents/{indent_id}/convert-to-po")
def convert_indent_to_po(indent_id: int, body: ConvertPoIn, db: Session = Depends(get_db),
                         business_id: str = Depends(current_business_id)):
    ind = db.query(PurchaseIndent).filter(PurchaseIndent.id == indent_id, PurchaseIndent.business_id == business_id).first()
    if not ind:
        raise HTTPException(404, "Indent not found")
    if ind.status not in ("OPEN", "APPROVED"):
        raise HTTPException(400, f"Indent is {ind.status} — cannot convert")
    vendor = db.query(MasterData).filter(MasterData.id == body.vendor_id, MasterData.business_id == business_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    lines = db.query(PurchaseIndentLine).filter(PurchaseIndentLine.indent_id == indent_id).all()
    if not lines:
        raise HTTPException(400, "Indent has no lines")
    from ...core.docnum import next_doc_number
    po_no = next_doc_number(db, business_id, "PO")
    total_qty = sum(float(l.qty or 0) for l in lines)
    po = FGPurchaseOrder(business_id=business_id, po_number=po_no, vendor_id=vendor.id, status="OPEN",
                         total_qty=total_qty, received_qty=0)
    db.add(po); db.flush()
    for l in lines:
        db.add(FGPurchaseLine(po_id=po.id, master_fg_id=l.master_fg_id or "", qty=float(l.qty or 0),
                              rate=float(l.rate_estimate or 0), received_qty=0))
    ind.status = "CONVERTED"
    ind.po_id = po.id
    db.commit(); db.refresh(po)
    return {"success": True, "indent_id": ind.id, "po_id": po.id, "po_number": po.po_number}

# ============== VENDOR RATE CONTRACTS ==============
class RateContractIn(BaseModel):
    vendor_id: str
    master_fg_id: Optional[str] = None
    item_code: Optional[str] = None
    rate: float
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    is_active: bool = True


@router.get("/rate-contracts")
def list_rate_contracts(vendor_id: Optional[str] = None, master_fg_id: Optional[str] = None,
                        db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(VendorRateContract).filter(VendorRateContract.business_id == business_id)
    if vendor_id:
        q = q.filter(VendorRateContract.vendor_id == vendor_id)
    if master_fg_id:
        q = q.filter(VendorRateContract.master_fg_id == master_fg_id)
    rows = q.order_by(VendorRateContract.id.desc()).limit(200).all()
    return [{
        "id": r.id, "vendor_id": r.vendor_id, "master_fg_id": r.master_fg_id, "item_code": r.item_code,
        "rate": float(r.rate or 0), "valid_from": r.valid_from.isoformat() if r.valid_from else None,
        "valid_to": r.valid_to.isoformat() if r.valid_to else None, "is_active": r.is_active,
    } for r in rows]


@router.post("/rate-contracts")
def create_rate_contract(body: RateContractIn, db: Session = Depends(get_db),
                         business_id: str = Depends(current_business_id)):
    vendor = db.query(MasterData).filter(MasterData.id == body.vendor_id, MasterData.business_id == business_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    rc = VendorRateContract(
        business_id=business_id, vendor_id=body.vendor_id, master_fg_id=body.master_fg_id,
        item_code=body.item_code, rate=body.rate, is_active=body.is_active,
        valid_from=datetime.fromisoformat(body.valid_from) if body.valid_from else None,
        valid_to=datetime.fromisoformat(body.valid_to) if body.valid_to else None,
    )
    db.add(rc); db.commit(); db.refresh(rc)
    return {"success": True, "id": rc.id, "rate": float(rc.rate)}


@router.put("/rate-contracts/{rc_id}")
def update_rate_contract(rc_id: int, body: RateContractIn, db: Session = Depends(get_db),
                         business_id: str = Depends(current_business_id)):
    rc = db.query(VendorRateContract).filter(VendorRateContract.id == rc_id, VendorRateContract.business_id == business_id).first()
    if not rc:
        raise HTTPException(404, "Rate contract not found")
    rc.vendor_id = body.vendor_id
    rc.master_fg_id = body.master_fg_id
    rc.item_code = body.item_code
    rc.rate = body.rate
    rc.is_active = body.is_active
    rc.valid_from = datetime.fromisoformat(body.valid_from) if body.valid_from else None
    rc.valid_to = datetime.fromisoformat(body.valid_to) if body.valid_to else None
    db.commit()
    return {"success": True, "id": rc.id}


@router.delete("/rate-contracts/{rc_id}")
def delete_rate_contract(rc_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rc = db.query(VendorRateContract).filter(VendorRateContract.id == rc_id, VendorRateContract.business_id == business_id).first()
    if not rc:
        raise HTTPException(404, "Rate contract not found")
    db.delete(rc); db.commit()
    return {"success": True}


def resolve_vendor_rate(db: Session, business_id: str, vendor_id: str, master_fg_id: str | None) -> float | None:
    """Active vendor rate contract for the FG (design+colour) or item_code. Returns rate or None."""
    now = datetime.now()
    q = db.query(VendorRateContract).filter(
        VendorRateContract.business_id == business_id,
        VendorRateContract.vendor_id == vendor_id,
        VendorRateContract.is_active == True,
    )
    if master_fg_id:
        q = q.filter(VendorRateContract.master_fg_id == master_fg_id)
    else:
        return None
    rows = q.all()
    for rc in rows:
        if rc.valid_from and rc.valid_from > now:
            continue
        if rc.valid_to and rc.valid_to < now:
            continue
        return float(rc.rate)
    return None
