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


# ============== PURCHASE RETURNS + DEBIT NOTE (PR3.9) ==============
class PRLineIn(BaseModel):
    master_fg_id: Optional[str] = None
    item_code: Optional[str] = None
    qty: float
    rate: float
    remarks: Optional[str] = None


class PRCreateIn(BaseModel):
    vendor_id: str
    po_id: Optional[int] = None
    grn_ref: Optional[str] = None
    reason: Optional[str] = None
    lines: list[PRLineIn]


@router.get("/purchase-returns")
def list_purchase_returns(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(PurchaseReturn).filter(PurchaseReturn.business_id == business_id).order_by(PurchaseReturn.id.desc()).limit(200).all()
    out = []
    for r in rows:
        lines = db.query(PurchaseReturnLine).filter(PurchaseReturnLine.return_id == r.id).all()
        out.append({
            "id": r.id, "return_no": r.return_no, "debit_note_no": r.debit_note_no,
            "vendor_id": r.vendor_id, "po_id": r.po_id, "grn_ref": r.grn_ref,
            "reason": r.reason, "total_qty": float(r.total_qty or 0), "total_amount": float(r.total_amount or 0),
            "status": r.status, "erpnext_debit_note": r.erpnext_debit_note,
            "lines": [{"id": l.id, "master_fg_id": l.master_fg_id, "item_code": l.item_code,
                       "qty": float(l.qty or 0), "rate": float(l.rate or 0), "amount": float(l.amount or 0)} for l in lines],
        })
    return out


@router.post("/purchase-returns")
def create_purchase_return(body: PRCreateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    vendor = db.query(MasterData).filter(MasterData.id == body.vendor_id, MasterData.business_id == business_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    if not body.lines:
        raise HTTPException(400, "At least one line required")

    cnt = db.query(PurchaseReturn).filter(PurchaseReturn.business_id == business_id).count() + 1
    return_no = f"PRET-{cnt:04d}"
    debit_no = f"DN-{cnt:04d}"

    total_qty = sum(float(l.qty or 0) for l in body.lines)
    total_amt = sum(float(l.qty or 0) * float(l.rate or 0) for l in body.lines)

    pr = PurchaseReturn(
        business_id=business_id, return_no=return_no, debit_note_no=debit_no,
        vendor_id=vendor.id, po_id=body.po_id, grn_ref=body.grn_ref, reason=body.reason,
        total_qty=total_qty, total_amount=total_amt, status="OPEN",
    )
    db.add(pr); db.flush()

    erp_items = []
    for l in body.lines:
        amt = float(l.qty or 0) * float(l.rate or 0)
        fg = None
        if l.master_fg_id:
            fg = db.query(MasterFG).filter(MasterFG.id == int(l.master_fg_id)).first()
        item_code = l.item_code or (fg.fg_code if fg else None)
        db.add(PurchaseReturnLine(
            return_id=pr.id, master_fg_id=l.master_fg_id, item_code=item_code,
            qty=l.qty, rate=l.rate, amount=amt, remarks=l.remarks,
        ))
        if item_code:
            erp_items.append({"item_code": item_code, "qty": float(l.qty), "rate": float(l.rate)})
    db.commit(); db.refresh(pr)

    # ERPNext Purchase Return (Debit Note) — draft; submitted if possible
    if erp_items:
        try:
            import asyncio
            from ...erpnext.client import erpnext_client
            from ...models.master import Store
            gd = db.query(Store).filter(Store.business_id == business_id, Store.type == "GODOWN").first()
            wh = (gd.erpnext_warehouse if gd and gd.erpnext_warehouse else None) or "Stores - ONNA"
            for it in erp_items:
                it["warehouse"] = wh
                it["qty"] = -abs(float(it["qty"]))
            inv = asyncio.run(erpnext_client.create_doc("Purchase Invoice", {
                "supplier": vendor.name,
                "company": "ONN Apparel",
                "is_return": 1,
                "update_stock": 1,
                "items": erp_items,
            }))
            try:
                asyncio.run(erpnext_client.submit_doc("Purchase Invoice", inv.get("name")))
            except Exception as se:
                print("Purchase Return (Debit Note) submit failed:", se)
            pr.erpnext_debit_note = inv.get("name")
            pr.status = "COMPLETED"
            db.commit()
        except Exception as e:
            print("ERPNext Purchase Return failed:", e)

    return {
        "success": True, "id": pr.id, "return_no": pr.return_no, "debit_note_no": pr.debit_note_no,
        "total_qty": float(pr.total_qty), "total_amount": float(pr.total_amount),
        "erpnext_debit_note": pr.erpnext_debit_note, "status": pr.status,
    }


@router.post("/purchase-returns/{pr_id}/cancel")
def cancel_purchase_return(pr_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    pr = db.query(PurchaseReturn).filter(PurchaseReturn.id == pr_id, PurchaseReturn.business_id == business_id).first()
    if not pr:
        raise HTTPException(404, "Purchase return not found")
    if pr.status == "COMPLETED":
        raise HTTPException(400, "Completed return cannot be cancelled")
    pr.status = "CANCELLED"
    db.commit()
    return {"success": True, "id": pr.id, "status": pr.status}


# ============== ACCOUNTS PAYABLE + AGEING + PAYMENTS (PR3.10) ==============
class APCreateIn(BaseModel):
    vendor_id: str
    invoice_ref: Optional[str] = None
    po_id: Optional[int] = None
    amount: float
    due_date: Optional[str] = None  # ISO date
    notes: Optional[str] = None


@router.get("/ap")
def list_ap(
    status: Optional[str] = None,
    vendor_id: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(AccountsPayable).filter(AccountsPayable.business_id == business_id)
    if status:
        q = q.filter(AccountsPayable.status == status)
    if vendor_id:
        q = q.filter(AccountsPayable.vendor_id == vendor_id)
    rows = q.order_by(AccountsPayable.id.desc()).limit(300).all()
    now = datetime.now()
    out = []
    for r in rows:
        bal = float(r.amount or 0) - float(r.paid_amount or 0)
        days = None
        if r.due_date:
            days = (now - r.due_date).days
        out.append({
            "id": r.id, "vendor_id": r.vendor_id, "invoice_ref": r.invoice_ref, "po_id": r.po_id,
            "amount": float(r.amount or 0), "paid_amount": float(r.paid_amount or 0), "balance": bal,
            "due_date": r.due_date.isoformat() if r.due_date else None,
            "overdue_days": days if (days is not None and days > 0 and bal > 0) else 0,
            "paid": bool(r.paid), "paid_at": r.paid_at.isoformat() if r.paid_at else None,
            "payment_ref": r.payment_ref, "status": r.status, "notes": r.notes,
        })
    return out


@router.post("/ap")
def create_ap(body: APCreateIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    vendor = db.query(MasterData).filter(MasterData.id == body.vendor_id, MasterData.business_id == business_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    if body.amount <= 0:
        raise HTTPException(400, "amount must be > 0")
    due = None
    if body.due_date:
        try:
            due = datetime.fromisoformat(body.due_date)
        except Exception:
            raise HTTPException(400, "due_date must be ISO date (YYYY-MM-DD)")
    ap = AccountsPayable(
        business_id=business_id, vendor_id=vendor.id, invoice_ref=body.invoice_ref,
        po_id=body.po_id, amount=body.amount, paid_amount=0, due_date=due,
        status="OPEN", notes=body.notes,
    )
    db.add(ap); db.commit(); db.refresh(ap)
    return {"success": True, "id": ap.id, "amount": float(ap.amount), "status": ap.status}


class APPayIn(BaseModel):
    amount: float
    payment_ref: Optional[str] = None


@router.post("/ap/{ap_id}/pay")
def pay_ap(ap_id: int, body: APPayIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    ap = db.query(AccountsPayable).filter(AccountsPayable.id == ap_id, AccountsPayable.business_id == business_id).first()
    if not ap:
        raise HTTPException(404, "AP record not found")
    if body.amount <= 0:
        raise HTTPException(400, "amount must be > 0")
    bal = float(ap.amount or 0) - float(ap.paid_amount or 0)
    if body.amount > bal + 0.01:
        raise HTTPException(400, f"Payment exceeds balance ({bal:.2f})")
    ap.paid_amount = float(ap.paid_amount or 0) + body.amount
    ap.payment_ref = body.payment_ref or ap.payment_ref
    if float(ap.paid_amount) >= float(ap.amount) - 0.01:
        ap.paid = True
        ap.paid_at = datetime.now()
        ap.status = "PAID"
    else:
        ap.status = "PARTIAL"
    db.commit()
    return {"success": True, "id": ap.id, "paid_amount": float(ap.paid_amount), "balance": float(ap.amount) - float(ap.paid_amount), "status": ap.status}


@router.get("/ap/ageing")
def ap_ageing(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Standard ageing buckets: Current (not due), 1-30, 31-60, 61-90, 90+ days overdue."""
    now = datetime.now()
    rows = db.query(AccountsPayable).filter(
        AccountsPayable.business_id == business_id, AccountsPayable.paid == False
    ).all()
    buckets = {"current": 0.0, "1_30": 0.0, "31_60": 0.0, "61_90": 0.0, "90_plus": 0.0, "total": 0.0}
    for r in rows:
        bal = float(r.amount or 0) - float(r.paid_amount or 0)
        if bal <= 0:
            continue
        buckets["total"] += bal
        if not r.due_date:
            buckets["current"] += bal
            continue
        days = (now - r.due_date).days
        if days <= 0:
            buckets["current"] += bal
        elif days <= 30:
            buckets["1_30"] += bal
        elif days <= 60:
            buckets["31_60"] += bal
        elif days <= 90:
            buckets["61_90"] += bal
        else:
            buckets["90_plus"] += bal
    return buckets


# ============== PROCUREMENT COGS → P&L RECONCILIATION (PR3.12) ==============
@router.get("/cogs-pnl")
def cogs_pnl(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    """Period P&L from ERPNext GL Entries + landed-cost absorption."""
    import asyncio
    from ...erpnext.client import erpnext_client

    filters = [["docstatus", "=", 1]]
    if date_from:
        filters.append(["posting_date", ">=", date_from])
    if date_to:
        filters.append(["posting_date", "<=", date_to])

    try:
        gle = asyncio.run(erpnext_client.get_list(
            "GL Entry",
            fields=["account", "debit", "credit", "posting_date"],
            filters=filters,
            limit=10000,
        ))
    except Exception as e:
        raise HTTPException(502, f"ERPNext GL fetch failed: {e}")

    sales_rev = 0.0
    cogs = 0.0
    purchases = 0.0
    tax_out = 0.0
    for g in gle:
        acc = (g.get("account") or "").lower()
        d = float(g.get("debit") or 0)
        c = float(g.get("credit") or 0)
        if acc.startswith("sales"):
            sales_rev += c - d
        elif acc.startswith("cost of goods sold"):
            cogs += d - c
        elif acc.startswith("stock received but not billed"):
            purchases += c - d
        elif "output tax" in acc or "gst" in acc:
            tax_out += c - d

    # landed cost absorption from our table in period
    q = db.query(LandedCost).filter(LandedCost.business_id == business_id)
    landed_total = 0.0
    for lc in q.all():
        if date_from and lc.created_at and lc.created_at.isoformat()[:10] < date_from:
            continue
        if date_to and lc.created_at and lc.created_at.isoformat()[:10] > date_to:
            continue
        landed_total += float(lc.total_landed or 0)

    gross_margin = sales_rev - cogs
    margin_pct = (gross_margin / sales_rev * 100.0) if sales_rev else 0.0

    return {
        "date_from": date_from, "date_to": date_to,
        "sales_revenue": round(sales_rev, 2),
        "cogs": round(cogs, 2),
        "gross_margin": round(gross_margin, 2),
        "gross_margin_pct": round(margin_pct, 2),
        "purchases_value": round(purchases, 2),
        "landed_cost_absorbed": round(landed_total, 2),
        "output_tax_collected": round(tax_out, 2),
    }
