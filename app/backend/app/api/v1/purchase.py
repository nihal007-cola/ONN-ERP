from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from typing import List, Optional
import math

from ...db.database import get_db
from ...security.auth import get_current_user, current_business_id
from ...models import User, MasterData, FGUnit, MasterFG
from ...models.pos import FGPurchaseOrder, FGPurchaseLine
from ...core.utils import generate_barcode_and_token

router = APIRouter(prefix="/purchase", tags=["Purchase (FG)"])


class POLineIn(BaseModel):
    master_fg_id: str
    qty: int
    rate: float = 0


class POCreateIn(BaseModel):
    vendor_id: str
    po_number: Optional[str] = None
    lines: List[POLineIn]


@router.get("/vendors")
def list_vendors(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(MasterData).filter(
        MasterData.business_id == business_id,
        MasterData.category == "FG_SUPPLIER",
        MasterData.status == "ACTIVE"
    ).all()
    return [{"id": r.id, "name": r.name, "gst_no": r.gst_no} for r in rows]


@router.post("/po")
def create_po(body: POCreateIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    vendor = db.query(MasterData).filter(MasterData.id == body.vendor_id, MasterData.business_id == business_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    if body.po_number:
        po_no = body.po_number
    else:
        from ...core.docnum import next_doc_number
        po_no = next_doc_number(db, business_id, "PO")
    total = sum(l.qty for l in body.lines)
    po = FGPurchaseOrder(business_id=business_id, po_number=po_no, vendor_id=vendor.id, status="OPEN", total_qty=total, received_qty=0)
    db.add(po); db.flush()
    from .procurement import resolve_vendor_rate
    for l in body.lines:
        rate = l.rate
        if not rate:
            cr = resolve_vendor_rate(db, business_id, vendor.id, l.master_fg_id)
            if cr:
                rate = cr
        db.add(FGPurchaseLine(po_id=po.id, master_fg_id=l.master_fg_id, qty=l.qty, rate=rate, received_qty=0))
    db.commit(); db.refresh(po)
    return {"success": True, "po_id": po.id, "po_number": po.po_number, "total_qty": po.total_qty}


@router.get("/pos")
def list_pos(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    pos = db.query(FGPurchaseOrder).filter(FGPurchaseOrder.business_id == business_id).order_by(FGPurchaseOrder.id.desc()).all()
    out = []
    for p in pos:
        lines = db.query(FGPurchaseLine).filter(FGPurchaseLine.po_id == p.id).all()
        out.append({
            "id": p.id, "po_number": p.po_number, "vendor_id": p.vendor_id, "status": p.status,
            "total_qty": p.total_qty, "received_qty": p.received_qty,
            "lines": [{"id": l.id, "master_fg_id": l.master_fg_id, "qty": l.qty, "received_qty": l.received_qty, "rate": float(l.rate)} for l in lines]
        })
    return out


class GRNLineIn(BaseModel):
    model_config = {"populate_by_name": True}
    line_id: int
    received_qty: int
    bin_location: Optional[str] = Field(default=None, alias="binLocation")


class GRNCreateIn(BaseModel):
    po_id: int
    lines: List[GRNLineIn]
    freight: float = 0
    duty: float = 0
    handling: float = 0
    other_charges: float = 0
    allocation_method: str = "QTY"  # QTY | VALUE


@router.post("/grn")
def receive_grn(body: GRNCreateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    po = db.query(FGPurchaseOrder).filter(FGPurchaseOrder.id == body.po_id, FGPurchaseOrder.business_id == business_id).first()
    if not po:
        raise HTTPException(404, "PO not found")

    minted = 0
    for item in body.lines:
        line = db.query(FGPurchaseLine).filter(FGPurchaseLine.id == item.line_id, FGPurchaseLine.po_id == po.id).first()
        if not line or item.received_qty <= 0:
            continue
        line.received_qty += item.received_qty
        po.received_qty += item.received_qty
        fg_row = db.query(MasterFG).filter(MasterFG.id == int(line.master_fg_id)).first() if line.master_fg_id else None
        size_val = (getattr(fg_row, "size", None) or None) if fg_row else None
        bin_loc = (getattr(item, "bin_location", None) or None)
        for _ in range(item.received_qty):
            bc, tok = generate_barcode_and_token(db, business_id)
            db.add(FGUnit(
                barcode_id=bc, scan_token=tok, business_id=business_id,
                store_id=None, master_fg_id=str(line.master_fg_id),
                source="PURCHASE", status="IN_STOCK",
                size=size_val, bin_location=bin_loc,
            ))
            minted += 1

    po.status = "RECEIVED" if po.received_qty >= po.total_qty else "PARTIAL"
    db.commit()

    # Landed cost: record + allocate per line (QTY or VALUE)
    total_landed = float(body.freight or 0) + float(body.duty or 0) + float(body.handling or 0) + float(body.other_charges or 0)
    if total_landed > 0:
        try:
            from ...models.pos import LandedCost
            # gather received lines
            rl = []
            for item in body.lines:
                line = db.query(FGPurchaseLine).filter(FGPurchaseLine.id == item.line_id).first()
                if line and item.received_qty > 0:
                    rl.append((line, float(line.rate or 0) * item.received_qty, item.received_qty))
            basis_total = sum(x[1] for x in rl) if (body.allocation_method or "").upper() == "VALUE" else sum(x[2] for x in rl)
            allocated = []
            for line, val, q in rl:
                share = (val if (body.allocation_method or "").upper() == "VALUE" else q) / basis_total if basis_total else 0
                alloc_amt = round(total_landed * share, 2)
                allocated.append({"line_id": line.id, "master_fg_id": line.master_fg_id, "allocated": alloc_amt})
            db.add(LandedCost(
                business_id=business_id, po_id=po.id, grn_ref=po.erpnext_po or f"PO-{po.id}",
                freight=body.freight, duty=body.duty, handling=body.handling, other_charges=body.other_charges,
                allocation_method=body.allocation_method, total_landed=total_landed,
                allocated_json=__import__("json").dumps(allocated),
            ))
            db.commit()
        except Exception as le:
            print("Landed cost record failed:", le)

    # ERPNext bridge (Purchase Receipt)
    try:
        import asyncio
        from ...erpnext.client import erpnext_client
        lines_payload = []
        for item in body.lines:
            line = db.query(FGPurchaseLine).filter(FGPurchaseLine.id == item.line_id).first()
            fg = db.query(MasterFG).filter(MasterFG.id == int(line.master_fg_id)).first() if line else None
            item_code = fg.fg_code if fg else "FG-TEST-001"
            # resolve tenant godown warehouse
            from ...models import Store
            gd = db.query(Store).filter(Store.business_id == business_id, Store.type == "GODOWN").first()
            wh = (gd.erpnext_warehouse if gd and gd.erpnext_warehouse else None) or "Stores - ONNA"
            lines_payload.append({"item_code": item_code, "qty": item.received_qty, "rate": float(line.rate), "warehouse": wh})
        if lines_payload:
            pr = asyncio.run(erpnext_client.create_doc("Purchase Receipt", {
                "supplier": "Sharma Garments",
                "company": "ONN Apparel",
                "items": lines_payload,
            }))
            try:
                asyncio.run(erpnext_client.submit_doc("Purchase Receipt", pr.get("name")))
            except Exception as se:
                print("Purchase Receipt submit failed:", se)
            po.erpnext_po = pr.get("name")
            db.commit()
    except Exception as e:
        print("ERPNext Purchase Receipt push failed:", e)

    return {"success": True, "po_id": po.id, "status": po.status, "minted_units": minted, "erpnext_receipt": po.erpnext_po}
