"""Phase 7 — B2B FG dispatch rework (Ginesys parity).

Size-matrix dispatch against a buyer order: auto-pick physical fg_units by
design+colour+size from the godown (no scanning), mark them DISPATCHED, create
a Delivery Challan first (two-step), then generate a GST Sales Invoice (using
the buyer party's WSP price list; CGST/SGST intra vs IGST inter) and push to
ERPNext.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ... import models
from ...models import FGUnit, MasterFG, MasterData, User
from ...models.pos import FGDispatchChallan, FGDispatchChallanLine
from ...models import DispatchRecord
from ...security.auth import get_current_user, current_business_id
from ...core.gst import apparel_tax_rate, DEFAULT_HSN, DEFAULT_STATE
from ...core.docnum import next_doc_number

router = APIRouter(prefix="/api", tags=["FG Dispatch (B2B)"])


def _clean(k: str) -> str:
    return (k or "").strip()


def _resolve_buyer(db: Session, business_id: str, buyer_name: str) -> Optional[MasterData]:
    if not buyer_name:
        return None
    return db.query(MasterData).filter(
        MasterData.business_id == business_id,
        MasterData.category == "BUYER",
        MasterData.name == buyer_name,
    ).first()


def _resolve_wsp_rate(db: Session, business_id: str, buyer: Optional[MasterData], master_fg_id: int) -> Optional[float]:
    """Resolve B2B rate: buyer's assigned price list -> WSP-type list -> None."""
    from ...models.master import PriceList, PriceListItem
    pl_id = getattr(buyer, "price_list_id", None) if buyer else None
    pl = None
    if pl_id:
        pl = db.query(PriceList).filter(PriceList.id == pl_id).first()
    if not pl:
        pl = db.query(PriceList).filter(
            PriceList.business_id == business_id, PriceList.price_type == "WSP",
            PriceList.is_active == True,  # noqa: E712
        ).order_by(PriceList.id.asc()).first()
    if not pl:
        return None
    item = db.query(PriceListItem).filter(
        PriceListItem.price_list_id == pl.id, PriceListItem.master_fg_id == int(master_fg_id),
    ).first()
    return float(item.rate) if item and item.rate is not None else None


# ---------------- FD7.1 size matrix ----------------
@router.get("/fg-dispatch/matrix/{buyer_order_id}")
def dispatch_matrix(buyer_order_id: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Size matrix for a buyer order: rows = design+colour, cols = sizes."""
    bo_id = _clean(buyer_order_id)
    bo = db.query(models.BuyerOrder).filter(
        models.BuyerOrder.business_id == business_id, models.BuyerOrder.buyer_order_id == bo_id,
    ).first()
    if not bo:
        raise HTTPException(404, "Buyer order not found")

    # PO size grid from ActivityLedger.extra_data
    ledger = db.query(models.ActivityLedger).filter(
        models.ActivityLedger.business_id == business_id,
        models.ActivityLedger.buyer_order_id == bo_id,
    ).order_by(models.ActivityLedger.id.asc()).first()
    sizes: list[str] = []
    order_cells: dict[tuple[str, str, str], int] = {}  # (design,color,size) -> order qty
    if ledger and ledger.extra_data:
        ed = ledger.extra_data if isinstance(ledger.extra_data, dict) else {}
        sizes = [str(s) for s in (ed.get("sizes") or [])]
        raw_grid = ed.get("gridRow") or []
        # normalize: gridRow may be a flat single row (list of scalars) or a list of rows
        if isinstance(raw_grid, list) and raw_grid and not isinstance(raw_grid[0], list):
            grid_rows = [raw_grid]
        elif isinstance(raw_grid, list):
            grid_rows = [r for r in raw_grid if isinstance(r, list)]
        else:
            grid_rows = []
        for row in grid_rows:
            if not isinstance(row, list) or len(row) < 3:
                continue
            design = str(row[1]); color = str(row[2])
            for i, sz in enumerate(sizes):
                cell_idx = 3 + i
                if cell_idx < len(row):
                    try:
                        q = int(float(row[cell_idx] or 0))
                    except Exception:
                        q = 0
                    if q > 0:
                        order_cells[(design, color, str(sz))] = order_cells.get((design, color, str(sz)), 0) + q

    # dispatched so far (from DispatchRecord by design/color/size)
    dispatched: dict[tuple[str, str, str], int] = {}
    for dr in db.query(DispatchRecord).filter(
        DispatchRecord.business_id == business_id, DispatchRecord.buyer_order_id == bo_id,
    ).all():
        key = (dr.design_name or "", dr.color or "", dr.size or "")
        dispatched[key] = dispatched.get(key, 0) + int(float(dr.dispatch_qty or 0))

    # available units per (design,color,size) from fg_units IN_STOCK at godown (store_id NULL or godown)
    godown_ids = [s.id for s in db.query(models.Store).filter(
        models.Store.business_id == business_id,
        models.Store.type.in_(["WAREHOUSE", "GODOWN"]),
    ).all()]
    avail_units: dict[tuple[str, str, str], int] = {}
    for u in db.query(FGUnit).filter(
        FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK",
        (FGUnit.store_id.is_(None)) | (FGUnit.store_id.in_(godown_ids)),
    ).all():
        fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
        if not fg:
            continue
        key = (fg.design_name or "", fg.color or "", (u.size or fg.size or "FREE"))
        avail_units[key] = avail_units.get(key, 0) + 1

    # build matrix rows
    rows_map: dict[tuple[str, str], dict[str, Any]] = {}
    all_keys = set(order_cells) | set(dispatched) | set(avail_units)
    for (design, color, size) in all_keys:
        rk = (design, color)
        row = rows_map.setdefault(rk, {"design": design, "color": color, "sizes": {}})
        oq = order_cells.get((design, color, size), 0)
        dq = dispatched.get((design, color, size), 0)
        av = avail_units.get((design, color, size), 0)
        rem = max(oq - dq, 0)
        if oq or dq or av:
            row["sizes"][size] = {"order_qty": oq, "dispatched_qty": dq, "remaining": rem, "available_units": av}

    return {
        "success": True, "buyer_order_id": bo_id,
        "buyer_order_no": bo.buyer_order_no, "buyer_name": bo.buyer_name,
        "sizes": sizes,
        "rows": list(rows_map.values()),
    }


# ---------------- FD7.2/7.4/7.5/7.6 create challan ----------------
class ChallanLineIn(BaseModel):
    design: str
    color: str
    sizes: dict[str, int]  # size -> qty


class ChallanIn(BaseModel):
    buyer_order_id: str
    rows: list[ChallanLineIn]
    buyer_state: Optional[str] = None
    buyer_gstin: Optional[str] = None
    remarks: Optional[str] = None


@router.post("/fg-dispatch/challan")
def create_challan(body: ChallanIn, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    bo_id = _clean(body.buyer_order_id)
    bo = db.query(models.BuyerOrder).filter(
        models.BuyerOrder.business_id == business_id, models.BuyerOrder.buyer_order_id == bo_id,
    ).first()
    if not bo:
        raise HTTPException(404, "Buyer order not found")
    if not body.rows:
        raise HTTPException(400, "No rows to dispatch")

    buyer = _resolve_buyer(db, business_id, bo.buyer_name)
    biz = db.query(models.Business).filter(models.Business.id == business_id).first()
    tenant_state = (getattr(biz, "state", None) or DEFAULT_STATE)
    buyer_state = body.buyer_state or (getattr(buyer, "state", None) if buyer else None)
    buyer_gstin = body.buyer_gstin or (getattr(buyer, "gst_no", None) if buyer else None)
    place_of_supply = buyer_state or tenant_state
    is_interstate = bool(buyer_state and buyer_state.strip().lower() != tenant_state.strip().lower())

    # godown ids for auto-pick
    godown_ids = [s.id for s in db.query(models.Store).filter(
        models.Store.business_id == business_id,
        models.Store.type.in_(["WAREHOUSE", "GODOWN"]),
    ).all()]

    challan_lines = []
    picked_all = []
    for r in body.rows:
        for size, qty in (r.sizes or {}).items():
            try:
                qty = int(qty or 0)
            except Exception:
                qty = 0
            if qty <= 0:
                continue
            # find MasterFG for design+colour+size (size may be in fg.size or fg_code)
            fg = db.query(MasterFG).filter(
                MasterFG.business_id == business_id,
                MasterFG.design_name == r.design, MasterFG.color == r.color,
            ).all()
            fg_match = None
            for f in fg:
                if (f.size or "FREE") == str(size) or str(size) in (f.fg_code or ""):
                    fg_match = f
                    break
            if not fg_match and len(fg) == 1:
                fg_match = fg[0]

            # auto-pick units by design+colour+size
            unit_q = db.query(FGUnit).filter(
                FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK",
                (FGUnit.store_id.is_(None)) | (FGUnit.store_id.in_(godown_ids)),
                FGUnit.size == str(size) if fg_match is None else FGUnit.size == str(size),
            )
            # narrow by master_fg if we found one
            if fg_match:
                unit_q = unit_q.filter(FGUnit.master_fg_id == str(fg_match.id))
            units = unit_q.order_by(FGUnit.id.asc()).limit(qty).all()
            if len(units) < qty:
                raise HTTPException(400, f"Not enough IN_STOCK units for {r.design}/{r.color}/{size}: need {qty}, have {len(units)}")
            picked_barcodes = [u.barcode_id for u in units]
            picked_all.extend(units)

            rate = _resolve_wsp_rate(db, business_id, buyer, int(fg_match.id)) if fg_match else None
            if rate is None:
                rate = 0.0
            tax_rate = float(apparel_tax_rate(rate))
            line_taxable = round(rate * qty, 2)
            cgst = sgst = igst = 0.0
            if is_interstate:
                igst = round(line_taxable * tax_rate / 100.0, 2)
            else:
                cgst = round(line_taxable * tax_rate / 200.0, 2)
                sgst = round(line_taxable * tax_rate / 200.0, 2)
            line_total = round(line_taxable + cgst + sgst + igst, 2)
            challan_lines.append({
                "master_fg_id": str(fg_match.id) if fg_match else None,
                "fg_code": fg_match.fg_code if fg_match else "",
                "design_name": r.design, "color": r.color, "size": str(size),
                "qty": qty, "unit_price": rate,
                "hsn_code": DEFAULT_HSN, "tax_rate": tax_rate,
                "line_taxable": line_taxable, "cgst_amount": cgst, "sgst_amount": sgst,
                "igst_amount": igst, "line_total": line_total,
                "barcodes": picked_barcodes,
            })

    if not challan_lines:
        raise HTTPException(400, "No valid dispatch lines")

    taxable_total = round(sum(l["line_taxable"] for l in challan_lines), 2)
    cgst_total = round(sum(l["cgst_amount"] for l in challan_lines), 2)
    sgst_total = round(sum(l["sgst_amount"] for l in challan_lines), 2)
    igst_total = round(sum(l["igst_amount"] for l in challan_lines), 2)
    grand_pre = taxable_total + cgst_total + sgst_total + igst_total
    grand_round = float(Decimal(str(grand_pre)).quantize(Decimal("1"), rounding="ROUND_HALF_UP"))
    round_off = round(grand_round - grand_pre, 2)

    challan_no = next_doc_number(db, business_id, "CHALLAN")
    ch = FGDispatchChallan(
        business_id=business_id, challan_no=challan_no,
        buyer_order_id=bo_id, buyer_order_no=bo.buyer_order_no,
        buyer_party_id=(buyer.id if buyer else None), buyer_name=bo.buyer_name,
        buyer_gstin=buyer_gstin, buyer_state=buyer_state, place_of_supply=place_of_supply,
        is_interstate=is_interstate, status="OPEN",
        price_list_id=(getattr(buyer, "price_list_id", None) if buyer else None),
        taxable_value=taxable_total, cgst_total=cgst_total, sgst_total=sgst_total,
        igst_total=igst_total, round_off=round_off, grand_total=grand_round,
        created_by=user.id,
    )
    db.add(ch); db.flush()
    for l in challan_lines:
        db.add(FGDispatchChallanLine(
            challan_id=ch.id, master_fg_id=l["master_fg_id"], fg_code=l["fg_code"],
            design_name=l["design_name"], color=l["color"], size=l["size"],
            qty=l["qty"], unit_price=l["unit_price"], hsn_code=l["hsn_code"], tax_rate=l["tax_rate"],
            line_taxable=l["line_taxable"], cgst_amount=l["cgst_amount"], sgst_amount=l["sgst_amount"],
            igst_amount=l["igst_amount"], line_total=l["line_total"],
            barcodes_json=json.dumps(l["barcodes"]),
        ))
        db.add(DispatchRecord(
            business_id=business_id,
            dispatch_id=f"{challan_no}-{l['size']}-{l['design_name'][:6]}-{l['color'][:4]}",
            buyer_order_id=bo_id, buyer_order_no=bo.buyer_order_no, buyer_name=bo.buyer_name,
            invoice_no="", challan_no=challan_no, fg_key="",
            design_name=l["design_name"], color=l["color"], size=l["size"],
            fg_qty=l["qty"], dispatch_qty=l["qty"], dispatched_by=(user.email or "admin"),
        ))
    # mark picked units DISPATCHED
    for u in picked_all:
        u.status = "DISPATCHED"
    db.commit(); db.refresh(ch)
    return {
        "success": True, "challan_id": ch.id, "challan_no": ch.challan_no,
        "status": ch.status, "taxable_value": taxable_total,
        "cgst_total": cgst_total, "sgst_total": sgst_total, "igst_total": igst_total,
        "round_off": round_off, "grand_total": grand_round,
        "is_interstate": is_interstate, "units_dispatched": len(picked_all),
        "lines": [{"design": l["design_name"], "color": l["color"], "size": l["size"],
                   "qty": l["qty"], "unit_price": l["unit_price"], "line_total": l["line_total"]}
                  for l in challan_lines],
    }


# ---------------- FD7.6/7.7 challan -> Sales Invoice ----------------
@router.post("/fg-dispatch/challan/{challan_id}/invoice")
def challan_to_invoice(challan_id: int, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    ch = db.query(FGDispatchChallan).filter(FGDispatchChallan.id == challan_id, FGDispatchChallan.business_id == business_id).first()
    if not ch:
        raise HTTPException(404, "Challan not found")
    if ch.status != "OPEN":
        raise HTTPException(400, f"Challan is {ch.status}")
    lines = db.query(FGDispatchChallanLine).filter(FGDispatchChallanLine.challan_id == ch.id).all()
    if not lines:
        raise HTTPException(400, "No lines on challan")

    inv_no = next_doc_number(db, business_id, "INVOICE")
    ch.invoice_no = inv_no
    ch.status = "INVOICED"
    ch.invoiced_at = datetime.now()

    # update DispatchRecords with invoice number (match by challan_no)
    for dr in db.query(DispatchRecord).filter(
        DispatchRecord.business_id == business_id, DispatchRecord.challan_no == ch.challan_no,
    ).all():
        dr.invoice_no = inv_no

    db.commit()

    # ERPNext Sales Invoice push (best-effort)
    erp_inv = None
    try:
        from ...erpnext.client import erpnext_client
        intra = not ch.is_interstate

        # ensure the buyer exists as an ERPNext Customer; else fall back to Walk-in
        erp_customer = ch.buyer_name or "Walk-in Customer"
        try:
            existing = asyncio.run(erpnext_client.get_list(
                "Customer", fields=["name"], filters={"name": erp_customer}, limit=1,
            ))
            if not existing:
                try:
                    asyncio.run(erpnext_client.create_doc("Customer", {
                        "customer_name": erp_customer,
                        "customer_group": "Retail",
                        "territory": "All Territories",
                    }))
                except Exception:
                    erp_customer = "Walk-in Customer"
        except Exception:
            erp_customer = "Walk-in Customer"

        items = []
        for l in lines:
            slab = "12%" if float(l.tax_rate or 0) >= 12 else "5%"
            tmpl = f"GST {slab} {'WB' if intra else 'IGST'} - ONNA"
            # pick a warehouse that actually holds stock for this item (fallback chain)
            wh = "Finished Goods - ONNA"
            try:
                bins = asyncio.run(erpnext_client.get_list(
                    "Bin", fields=["warehouse", "actual_qty"],
                    filters={"item_code": l.fg_code or "FG-TEST-001"}, limit=20,
                ))
                avail = [b for b in (bins or []) if float(b.get("actual_qty") or 0) >= float(l.qty or 0)]
                if avail:
                    wh = avail[0]["warehouse"]
            except Exception:
                pass
            items.append({
                "item_code": l.fg_code or "FG-TEST-001", "qty": l.qty,
                "price_list_rate": float(l.unit_price or 0), "rate": float(l.unit_price or 0),
                "warehouse": wh, "gst_hsn_code": l.hsn_code or DEFAULT_HSN,
                "item_tax_template": tmpl,
            })
        payload = {
            "customer": erp_customer,
            "company": "ONN Apparel", "posting_date": datetime.now().date().isoformat(),
            "selling_price_list": "Standard Selling", "price_list_currency": "INR", "plc_conversion_rate": 1,
            "currency": "INR", "conversion_rate": 1, "update_stock": 1,
            "items": items,
        }
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", payload))
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("B2B Sales Invoice submit failed:", str(se)[:200])
        erp_inv = inv.get("name")
        ch.erpnext_invoice = erp_inv
        db.commit()
    except Exception as e:
        print("B2B ERPNext push failed:", str(e)[:300])

    return {"success": True, "challan_id": ch.id, "invoice_no": inv_no, "status": ch.status,
            "erpnext_invoice": erp_inv, "grand_total": float(ch.grand_total or 0)}


@router.get("/fg-dispatch/challans")
def list_challans(status: Optional[str] = None, buyer_order_id: Optional[str] = None,
                  db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(FGDispatchChallan).filter(FGDispatchChallan.business_id == business_id)
    if status:
        q = q.filter(FGDispatchChallan.status == status)
    if buyer_order_id:
        q = q.filter(FGDispatchChallan.buyer_order_id == _clean(buyer_order_id))
    rows = q.order_by(FGDispatchChallan.id.desc()).limit(200).all()
    return [{
        "id": c.id, "challan_no": c.challan_no, "invoice_no": c.invoice_no,
        "buyer_order_id": c.buyer_order_id, "buyer_name": c.buyer_name,
        "status": c.status, "grand_total": float(c.grand_total or 0),
        "is_interstate": c.is_interstate,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "erpnext_invoice": c.erpnext_invoice,
    } for c in rows]


@router.get("/fg-dispatch/challan/{challan_id}")
def get_challan(challan_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    ch = db.query(FGDispatchChallan).filter(FGDispatchChallan.id == challan_id, FGDispatchChallan.business_id == business_id).first()
    if not ch:
        raise HTTPException(404, "Challan not found")
    lines = db.query(FGDispatchChallanLine).filter(FGDispatchChallanLine.challan_id == ch.id).all()
    return {
        "id": ch.id, "challan_no": ch.challan_no, "invoice_no": ch.invoice_no,
        "buyer_order_id": ch.buyer_order_id, "buyer_order_no": ch.buyer_order_no,
        "buyer_name": ch.buyer_name, "buyer_gstin": ch.buyer_gstin, "buyer_state": ch.buyer_state,
        "place_of_supply": ch.place_of_supply, "is_interstate": ch.is_interstate,
        "status": ch.status, "taxable_value": float(ch.taxable_value or 0),
        "cgst_total": float(ch.cgst_total or 0), "sgst_total": float(ch.sgst_total or 0),
        "igst_total": float(ch.igst_total or 0), "round_off": float(ch.round_off or 0),
        "grand_total": float(ch.grand_total or 0), "erpnext_invoice": ch.erpnext_invoice,
        "lines": [{
            "design_name": l.design_name, "color": l.color, "size": l.size, "qty": l.qty,
            "unit_price": float(l.unit_price or 0), "tax_rate": float(l.tax_rate or 0),
            "line_taxable": float(l.line_taxable or 0), "cgst_amount": float(l.cgst_amount or 0),
            "sgst_amount": float(l.sgst_amount or 0), "igst_amount": float(l.igst_amount or 0),
            "line_total": float(l.line_total or 0), "barcodes": json.loads(l.barcodes_json or "[]"),
        } for l in lines],
    }


@router.post("/fg-dispatch/challan/{challan_id}/cancel")
def cancel_challan(challan_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    ch = db.query(FGDispatchChallan).filter(FGDispatchChallan.id == challan_id, FGDispatchChallan.business_id == business_id).first()
    if not ch:
        raise HTTPException(404, "Challan not found")
    if ch.status != "OPEN":
        raise HTTPException(400, f"Challan is {ch.status}")
    lines = db.query(FGDispatchChallanLine).filter(FGDispatchChallanLine.challan_id == ch.id).all()
    released = 0
    for l in lines:
        for bc in json.loads(l.barcodes_json or "[]"):
            u = db.query(FGUnit).filter(FGUnit.barcode_id == bc, FGUnit.business_id == business_id).first()
            if u and u.status == "DISPATCHED":
                u.status = "IN_STOCK"
                released += 1
    ch.status = "CANCELLED"
    db.commit()
    return {"success": True, "challan_id": ch.id, "status": ch.status, "units_released": released}
