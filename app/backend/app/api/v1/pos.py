from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel
from typing import Optional, List
import io, base64

from ...db.database import get_db
from ...security.auth import get_current_user, current_business_id
from ...models import User, FGUnit, Store, MasterFG, Business
from ...models.pos import StockTransfer, POSSession, POSOrder, POSOrderLine

router = APIRouter(prefix="/api", tags=["POS"])

# ---------- Public QR landing ----------
@router.get("/s/{token}", response_class=HTMLResponse)
def scan_landing(token: str):
    return """<!doctype html><html><head><meta charset='utf-8'><title>ONNerp</title>
    <style>body{background:#0f172a;color:#e6edf3;font-family:system-ui;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center;}
    .box{padding:40px;border:1px solid #30363d;border-radius:16px;max-width:400px;}
    h1{color:#38bdf8;margin:0 0 12px;}p{color:#8b949e;font-size:16px;line-height:1.5;}</style></head>
    <body><div class='box'>
      <h1>OfficesONN</h1>
      <p><b>Get ONNerp.</b><br>Connect with our admin.</p>
    </div></body></html>"""

# ---------- FG Unit Scan by token ----------
@router.get("/fg-unit/scan-by-token/{token}")
def scan_by_token(token: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    unit = db.query(FGUnit).filter(FGUnit.scan_token == token, FGUnit.business_id == business_id).first()
    if not unit:
        raise HTTPException(404, "Invalid or expired scan token")
    fg = db.query(MasterFG).filter(MasterFG.id == int(unit.master_fg_id)).first() if unit.master_fg_id else None
    return {
        "id": unit.id, "barcode_id": unit.barcode_id, "status": unit.status,
        "store_id": unit.store_id, "source": unit.source, "minted_at": unit.minted_at,
        "fg": {"id": fg.id, "fg_code": fg.fg_code, "design_name": fg.design_name, "color": fg.color} if fg else None
    }

# ---------- QR PNG for unit ----------
@router.get("/fg-unit/{barcode_id}/qr.png")
def unit_qr_png(barcode_id: str, db: Session = Depends(get_db)):
    unit = db.query(FGUnit).filter(FGUnit.barcode_id == barcode_id).first()
    if not unit:
        raise HTTPException(404, "Unit not found")
    import qrcode
    from ...core.config import settings
    base = (settings.scan_base_url or "https://onnerp.officesofnawnitnihal.com").rstrip("/")
    url = f"{base}/s/{unit.scan_token}"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")

# ---------- Stores CRUD ----------
class StoreIn(BaseModel):
    id: Optional[str] = None
    name: str
    type: str = "RETAIL"  # WAREHOUSE | GODOWN | RETAIL | POS
    address: Optional[str] = None
    business_id: Optional[str] = None

@router.get("/stores")
def list_stores(business_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # platform admin may query any tenant's stores via ?business_id=...
    if user.business_id == 'BIZ-SYS-001' and business_id:
        bid = business_id
    else:
        bid = user.business_id
    rows = db.query(Store).filter(Store.business_id == bid, Store.is_active == True).all()
    return [{"id": r.id, "name": r.name, "type": r.type, "address": r.address, "is_active": r.is_active} for r in rows]

@router.post("/stores")
def create_store(body: StoreIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # platform admin can create for a chosen tenant; otherwise use caller's tenant
    target_biz = body.business_id if (user.business_id == 'BIZ-SYS-001' and body.business_id) else user.business_id
    if not target_biz:
        raise HTTPException(400, "business_id required")
    sid = body.id or f"ST-{body.name[:4].upper()}-{len(db.query(Store).filter(Store.business_id == target_biz).all())+1:03d}"
    if db.query(Store).filter(Store.id == sid).first():
        raise HTTPException(409, "Store id already exists")
    st = Store(id=sid, business_id=target_biz, name=body.name, type=body.type, address=body.address, is_active=True)

    wh_name = None
    wh_err = None
    try:
        import asyncio
        from ...erpnext.client import erpnext_client
        from ...models import Business
        biz = db.query(Business).filter(Business.id == target_biz).first()
        company = biz.name if biz else "ONN Apparel"
        comp_doc = asyncio.run(erpnext_client.get_doc("Company", company))
        abbr = comp_doc.get("abbr") or ""
        short_name = body.name.replace(" - " + abbr, "").strip()
        wh_doc = asyncio.run(erpnext_client.create_doc("Warehouse", {
            "warehouse_name": short_name,
            "company": company,
            "warehouse_type": "Transit" if body.type == "GODOWN" else "Default",
        }))
        wh_name = wh_doc.get("name")
        st.erpnext_warehouse = wh_name
    except Exception as e:
        wh_err = str(e)[:200]
        print("ERPNext Warehouse auto-create failed:", wh_err)

    db.add(st); db.commit(); db.refresh(st)
    return {"id": st.id, "name": st.name, "type": st.type, "business_id": st.business_id,
            "erpnext_warehouse": st.erpnext_warehouse, "erpnext_warning": wh_err}

# ---------- Stock Transfers ----------
class TransferOutIn(BaseModel):
    barcodes: List[str]
    from_store_id: str
    to_store_id: str

@router.post("/pos/transfer-out")
def transfer_out(body: TransferOutIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    # --- Retail price gate (Ginesys): RSP price list must have a rate for the design+colour ---
    from .pricing import resolve_rate_for_unit
    missing_price = []
    for bc in body.barcodes:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == bc, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK").first()
        if not u:
            continue
        fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
        rsp = resolve_rate_for_unit(db, business_id, fg.id if fg else None, store_id=body.from_store_id, price_type="RSP")
        if not rsp or rsp <= 0:
            label = (fg.design_name + ' / ' + fg.color) if fg else bc
            if label not in missing_price:
                missing_price.append(label)
    if missing_price:
        raise HTTPException(400, "RSP price not set in price list for: " + ", ".join(missing_price) + ". Set RSP rate first.")

    count = 0
    for bc in body.barcodes:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == bc, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK").first()
        if not u: continue
        u.status = "IN_TRANSIT"
        u.store_id = body.from_store_id
        db.add(StockTransfer(business_id=business_id, barcode=bc, from_store_id=body.from_store_id, to_store_id=body.to_store_id, status="IN_TRANSIT", scanned_out_by=user.id))
        count += 1
    db.commit()

    # --- ERPNext Material Transfer Stock Entry ---
    erpnext_entries = []
    try:
        import asyncio
        from ...erpnext.client import erpnext_client
        from_s = db.query(Store).filter(Store.id == body.from_store_id).first()
        to_s = db.query(Store).filter(Store.id == body.to_store_id).first()
        src_wh = (from_s.erpnext_warehouse if from_s else None) or "Stores - ONNA"
        dst_wh = (to_s.erpnext_warehouse if to_s else None) or "Stores - ONNA"
        # group by item_code -> qty
        item_qty = {}
        for bc in body.barcodes:
            u = db.query(FGUnit).filter(FGUnit.barcode_id == bc).first()
            fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u and u.master_fg_id else None
            item_code = fg.fg_code if fg else "FG-TEST-001"
            item_qty[item_code] = item_qty.get(item_code, 0) + 1
        if item_qty:
            items_payload = [{"item_code": ic, "qty": qty, "s_warehouse": src_wh, "t_warehouse": dst_wh} for ic, qty in item_qty.items()]
            se = asyncio.run(erpnext_client.create_doc("Stock Entry", {
                "stock_entry_type": "Material Transfer",
                "purpose": "Material Transfer",
                "company": "ONN Apparel",
                "items": items_payload,
            }))
            try:
                asyncio.run(erpnext_client.submit_doc("Stock Entry", se.get("name")))
            except Exception as se_err:
                print("Stock Entry submit failed:", se_err)
            erpnext_entries.append(se.get("name"))
    except Exception as e:
        print("ERPNext Stock Entry (transfer) failed:", e)

    return {"success": True, "transferred_out": count, "erpnext_entries": erpnext_entries}

class TransferInIn(BaseModel):
    barcodes: List[str]
    to_store_id: str

@router.post("/pos/transfer-in")
def transfer_in(body: TransferInIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    count = 0
    for bc in body.barcodes:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == bc, FGUnit.business_id == business_id, FGUnit.status == "IN_TRANSIT").first()
        if not u: continue
        tr = db.query(StockTransfer).filter(StockTransfer.barcode == bc, StockTransfer.status == "IN_TRANSIT").order_by(StockTransfer.id.desc()).first()
        if tr:
            tr.status = "COMPLETED"
            tr.scanned_in_at = func.now()
            tr.scanned_in_by = user.id
        u.status = "IN_STOCK"
        u.store_id = body.to_store_id
        count += 1
    db.commit()
    return {"success": True, "transferred_in": count}

# ---------- POS Session ----------
class SessionOpenIn(BaseModel):
    store_id: str
    opening_cash: float = 0

@router.post("/pos/session/open")
def session_open(body: SessionOpenIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    sess = POSSession(business_id=business_id, store_id=body.store_id, cashier_id=user.id, opening_cash=body.opening_cash, status="OPEN")
    db.add(sess); db.commit(); db.refresh(sess)
    return {"session_id": sess.id, "status": sess.status}

class DenominationIn(BaseModel):
    denomination: int
    qty: int = 0

class SessionCloseIn(BaseModel):
    session_id: int
    closing_cash: float = 0
    denominations: Optional[List[DenominationIn]] = None
    cash_difference_reason: Optional[str] = None

@router.post("/pos/session/close")
def session_close(body: SessionCloseIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    sess = db.query(POSSession).filter(POSSession.id == body.session_id, POSSession.business_id == business_id).first()
    if not sess: raise HTTPException(404, "Session not found")
    # PO4.7 — if denominations provided, derive closing_cash from them
    if body.denominations:
        from ...models.pos import POSCashDenomination
        # clear any prior denomination rows for this session (idempotent close)
        db.query(POSCashDenomination).filter(POSCashDenomination.session_id == sess.id).delete()
        derived = 0.0
        for d in body.denominations:
            amt = float(d.denomination) * int(d.qty)
            derived += amt
            db.add(POSCashDenomination(
                session_id=sess.id, denomination=int(d.denomination),
                qty=int(d.qty), amount=amt,
            ))
        sess.closing_cash = round(derived, 2)
    else:
        sess.closing_cash = body.closing_cash
    if body.cash_difference_reason is not None:
        sess.cash_difference_reason = body.cash_difference_reason
    sess.status = "CLOSED"
    sess.closed_at = func.now()
    db.commit()
    return {"success": True, "session_id": sess.id, "status": "CLOSED", "closing_cash": float(sess.closing_cash or 0)}


@router.get("/pos/session/{session_id}/denominations")
def session_denominations(session_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    sess = db.query(POSSession).filter(POSSession.id == session_id, POSSession.business_id == business_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    from ...models.pos import POSCashDenomination
    rows = db.query(POSCashDenomination).filter(POSCashDenomination.session_id == session_id).order_by(POSCashDenomination.denomination.desc()).all()
    total = round(sum(float(r.amount or 0) for r in rows), 2)
    return {
        "session_id": session_id,
        "denominations": [{"denomination": r.denomination, "qty": r.qty, "amount": float(r.amount or 0)} for r in rows],
        "total": total,
    }

# ---------- Invoice numbering ----------
def _next_invoice_number(db: Session, business_id: str, store_id: str) -> str:
    """Invoice number from the Document Numbering Scheme (Ginesys-style, supplier series)."""
    from ...core.docnum import next_doc_number
    return next_doc_number(db, business_id, "INVOICE", site_id=store_id)

# ---------- POS Quote (live GST/discount breakdown) ----------
class QuoteLineIn(BaseModel):
    barcode: str
    unit_price: Optional[float] = None
    qty: int = 1
    discount_pct: float = 0
    discount_amount: float = 0

class QuoteIn(BaseModel):
    store_id: str
    lines: List[QuoteLineIn]
    bill_discount: float = 0
    bill_discount_type: str = "AMOUNT"  # AMOUNT | PERCENT
    customer_state: Optional[str] = None
    customer_gstin: Optional[str] = None
    coupon_code: Optional[str] = None

@router.post("/pos/quote")
def pos_quote(body: QuoteIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    from ...core.gst import compute_bill_breakdown, DEFAULT_STATE
    st_row = db.query(Store).filter(Store.id == body.store_id).first()
    store_state = (getattr(st_row, "state", None) if st_row else None) or DEFAULT_STATE
    lines_payload = []
    for l in body.lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == l.barcode, FGUnit.business_id == business_id).first()
        if not u:
            raise HTTPException(404, f"Unit {l.barcode} not found")
        fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
        unit_price = l.unit_price if l.unit_price is not None else 0.0
        if l.unit_price is None and fg:
            try:
                from .pricing import resolve_rate_for_unit
                r = resolve_rate_for_unit(db, business_id, fg.id, store_id=body.store_id, price_type="RSP")
                if r is not None:
                    unit_price = r
            except Exception:
                pass
            if not unit_price and fg.fg_code:
                from ...core.gst import fetch_erpnext_item_price_sync
                unit_price = fetch_erpnext_item_price_sync(fg.fg_code)
        lines_payload.append({
            "barcode_id": l.barcode,
            "fg_code": fg.fg_code if fg else "",
            "design_name": fg.design_name if fg else "",
            "color": fg.color if fg else "",
            "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
            "unit_price": unit_price,
            "qty": l.qty,
            "discount_pct": l.discount_pct,
            "discount_amount": l.discount_amount,
            "hsn_code": None,
        })
    # PO4.2 — full Ginesys promotions engine (auto-apply + coupon + stacking)
    bill_discount = body.bill_discount
    bill_discount_type = body.bill_discount_type
    promos_applied = []
    try:
        from ...core.promotions import evaluate_promotions
        subtotal = sum((l.get("unit_price") or 0) * (l.get("qty") or 1) for l in lines_payload)
        # customer segment: B2B when a customer_gstin present else WALK_IN
        segment = "B2B" if body.customer_gstin else "WALK_IN"
        ev = evaluate_promotions(
            db, business_id, lines_payload,
            store_id=body.store_id, customer_segment=segment,
            coupon_code=body.coupon_code, subtotal=subtotal,
        )
        # merge line-level discounts
        for l in lines_payload:
            bc = l.get("barcode_id")
            add_pct = ev["line_pct"].get(bc, 0.0)
            add_amt = ev["line_amt"].get(bc, 0.0)
            if add_pct:
                l["discount_pct"] = float(l.get("discount_pct") or 0) + add_pct
            if add_amt:
                l["discount_amount"] = float(l.get("discount_amount") or 0) + add_amt
        if ev["bill_discount"]:
            bill_discount = float(bill_discount or 0) + ev["bill_discount"]
            bill_discount_type = "AMOUNT"
        promos_applied = ev["applied"]
    except Exception as e:
        print("promo apply error:", e)

    b = compute_bill_breakdown(
        lines_payload,
        store_state=store_state,
        customer_state=body.customer_state,
        customer_gstin=body.customer_gstin,
        bill_discount=bill_discount,
        bill_discount_type=bill_discount_type,
    )
    b["promotion"] = promos_applied[0] if promos_applied else None
    b["promotions"] = promos_applied
    return {"success": True, "breakdown": b}

# ---------- POS Sale ----------
class SaleLineIn(BaseModel):
    barcode: str
    unit_price: Optional[float] = None
    qty: int = 1
    discount_pct: float = 0
    discount_amount: float = 0

class TenderIn(BaseModel):
    method: str  # CASH | CARD | UPI | WALLET | GIFT | CREDIT
    amount: float
    ref: Optional[str] = None

class SaleIn(BaseModel):
    store_id: str
    session_id: Optional[int] = None
    offline_id: Optional[str] = None
    payment_method: str = "CASH"
    paid_amount: float = 0
    lines: List[SaleLineIn]
    # extended (optional for backwards compat)
    bill_discount: float = 0
    bill_discount_type: str = "AMOUNT"
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = None
    customer_state: Optional[str] = None
    tenders: Optional[List[TenderIn]] = None
    channel: str = "STORE"
    coupon_code: Optional[str] = None
    discount_request_id: Optional[int] = None

@router.post("/pos/sale")
def pos_sale(body: SaleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    if body.offline_id:
        existing = db.query(POSOrder).filter(POSOrder.offline_id == body.offline_id).first()
        if existing:
            return {"success": True, "duplicate": True, "order_id": existing.id, "erpnext_invoice": existing.erpnext_invoice, "invoice_number": existing.invoice_number}

    # MT8.1 — B2B (customer GSTIN present) requires customer name + mobile
    if body.customer_gstin:
        if not (body.customer_name or "").strip():
            raise HTTPException(400, "B2B sale requires customer_name")
        if not (body.customer_phone or "").strip():
            raise HTTPException(400, "B2B sale requires customer_phone")

    from ...core.gst import compute_bill_breakdown, fetch_erpnext_item_price_sync, DEFAULT_STATE
    import asyncio, json as _json
    from ...erpnext.client import erpnext_client

    st_row = db.query(Store).filter(Store.id == body.store_id).first()
    store_state = (getattr(st_row, "state", None) if st_row else None) or DEFAULT_STATE
    wh = (st_row.erpnext_warehouse if st_row and st_row.erpnext_warehouse else None) or "Stores - ONNA"

    # ---- resolve lines + unit metadata ----
    units_map = {}
    lines_payload = []
    for l in body.lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == l.barcode, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK").first()
        if not u:
            db.rollback()
            raise HTTPException(400, f"Unit {l.barcode} not available in stock")
        fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
        unit_price = l.unit_price
        if unit_price is None and fg:
            try:
                from .pricing import resolve_rate_for_unit
                r = resolve_rate_for_unit(db, business_id, fg.id, store_id=body.store_id, price_type="RSP")
                if r is not None:
                    unit_price = r
            except Exception:
                pass
            if unit_price is None and fg.fg_code:
                unit_price = fetch_erpnext_item_price_sync(fg.fg_code)
        unit_price = float(unit_price or 0)
        units_map[l.barcode] = (u, fg)
        lines_payload.append({
            "barcode_id": l.barcode,
            "fg_code": fg.fg_code if fg else "",
            "design_name": fg.design_name if fg else "",
            "color": fg.color if fg else "",
            "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
            "unit_price": unit_price,
            "qty": l.qty,
            "discount_pct": l.discount_pct,
            "discount_amount": l.discount_amount,
            "hsn_code": None,
        })

    # PO4.2 — full Ginesys promotions engine (auto-apply + coupon + stacking)
    bill_discount = body.bill_discount
    bill_discount_type = body.bill_discount_type
    promos_applied = []
    try:
        from ...core.promotions import evaluate_promotions
        subtotal = sum((l.get("unit_price") or 0) * (l.get("qty") or 1) for l in lines_payload)
        segment = "B2B" if body.customer_gstin else "WALK_IN"
        ev = evaluate_promotions(
            db, business_id, lines_payload,
            store_id=body.store_id, customer_segment=segment,
            coupon_code=body.coupon_code, subtotal=subtotal,
        )
        for l in lines_payload:
            bc = l.get("barcode_id")
            add_pct = ev["line_pct"].get(bc, 0.0)
            add_amt = ev["line_amt"].get(bc, 0.0)
            if add_pct:
                l["discount_pct"] = float(l.get("discount_pct") or 0) + add_pct
            if add_amt:
                l["discount_amount"] = float(l.get("discount_amount") or 0) + add_amt
        if ev["bill_discount"]:
            bill_discount = float(bill_discount or 0) + ev["bill_discount"]
            bill_discount_type = "AMOUNT"
        promos_applied = ev["applied"]
    except Exception as e:
        print("promo apply error:", e)

    # PO4.3 — consume approved OTP discount (manual discount with manager approval)
    approved_discount = None
    if body.discount_request_id:
        try:
            from .discount_approval import consume_approved_discount
            _cart_for_hash = [{"barcode": l.get("barcode_id"), "qty": l.get("qty") or 1} for l in lines_payload]
            _row = consume_approved_discount(db, business_id, body.discount_request_id, _cart_for_hash)
            _dtype = (_row.discount_type or "PCT").upper()
            _dval = float(_row.discount_value or 0)
            if _row.barcode:
                # line-level: find the line and apply
                for l in lines_payload:
                    if l.get("barcode_id") == _row.barcode:
                        if _dtype == "PCT":
                            l["discount_pct"] = float(l.get("discount_pct") or 0) + _dval
                        else:
                            l["discount_amount"] = float(l.get("discount_amount") or 0) + _dval
                        break
            else:
                # bill-level
                if _dtype == "PCT":
                    # convert pct of subtotal to AMOUNT bill discount
                    _sub = sum((float(l.get("unit_price") or 0) * int(l.get("qty") or 1)) for l in lines_payload)
                    bill_discount = float(bill_discount or 0) + round(_sub * _dval / 100.0, 2)
                else:
                    bill_discount = float(bill_discount or 0) + _dval
                bill_discount_type = "AMOUNT"
            approved_discount = {"id": _row.id, "discount_type": _dtype, "discount_value": _dval, "barcode": _row.barcode}
        except HTTPException:
            raise
        except Exception as _e:
            print("discount approval consume error:", _e)

    b = compute_bill_breakdown(
        lines_payload,
        store_state=store_state,
        customer_state=body.customer_state,
        customer_gstin=body.customer_gstin,
        bill_discount=bill_discount,
        bill_discount_type=bill_discount_type,
    )

    # ---- tenders ----
    tenders_list = []
    if body.tenders:
        tenders_list = [{"method": t.method, "amount": float(t.amount), "ref": t.ref} for t in body.tenders]
        tenders_sum = sum(t["amount"] for t in tenders_list)
        if abs(tenders_sum - b["grand_total"]) > 0.01:
            raise HTTPException(400, f"Tenders sum {tenders_sum} != grand_total {b['grand_total']}")
        payment_method = tenders_list[0]["method"] if len(tenders_list) == 1 else "SPLIT"
    else:
        # legacy single-tender path
        payment_method = body.payment_method
        tenders_list = [{"method": payment_method, "amount": float(b["grand_total"])}]
    paid_amount = sum(t["amount"] for t in tenders_list)

    # ---- invoice number + persist ----
    inv_no = _next_invoice_number(db, business_id, body.store_id)
    order = POSOrder(
        business_id=business_id, store_id=body.store_id, session_id=body.session_id,
        cashier_id=user.id, offline_id=body.offline_id,
        total_amount=b["taxable_value"], paid_amount=paid_amount,
        payment_method=payment_method, status="PAID",
        invoice_number=inv_no, channel=body.channel or "STORE",
        customer_name=body.customer_name, customer_phone=body.customer_phone,
        customer_gstin=body.customer_gstin, customer_state=body.customer_state or store_state,
        taxable_value=b["taxable_value"], discount_total=b["discount_total"],
        cgst_total=b["cgst_total"], sgst_total=b["sgst_total"], igst_total=b["igst_total"],
        round_off=b["round_off"], grand_total=b["grand_total"],
        tenders_json=_json.dumps(tenders_list),
    )
    db.add(order); db.flush()

    # PO4.6 — redeem gift vouchers (method GIFT with ref = voucher code), now that order.id exists
    try:
        from .pos_extras import redeem_voucher
        for t in tenders_list:
            if (t.get("method") or "").upper() == "GIFT":
                if not t.get("ref"):
                    raise HTTPException(400, "Gift voucher tender needs ref = voucher code")
                redeem_voucher(
                    db, business_id, t["ref"], float(t["amount"]),
                    order_id=order.id, store_id=body.store_id, redeemed_by=user.id,
                )
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(400, f"Gift voucher redeem failed: {e}")

    for bl in b["lines"]:
        u, fg = units_map.get(bl["barcode_id"], (None, None))
        if u:
            u.status = "SOLD"
        db.add(POSOrderLine(
            pos_order_id=order.id, barcode=bl["barcode_id"],
            master_fg_id=u.master_fg_id if u else None,
            unit_price=bl["unit_price"], qty=bl["qty"],
            hsn_code=bl["hsn_code"], tax_rate=bl["tax_rate"],
            cgst_amount=bl["cgst_amount"], sgst_amount=bl["sgst_amount"], igst_amount=bl["igst_amount"],
            discount_pct=bl["discount_pct"], discount_amount=bl["discount_amount"],
            line_taxable=bl["line_taxable"], line_total=bl["line_total"],
            fg_code=bl["fg_code"], design_name=bl["design_name"], color=bl["color"], size=bl["size"],
        ))
    db.commit(); db.refresh(order)

    # ---- ERPNext Sales Invoice push (best-effort) ----
    try:
        intra = not b["is_interstate"]
        erp_items = []
        for bl in b["lines"]:
            rate = bl["tax_rate"]
            slab = "12%" if rate >= 12 else "5%"
            if intra:
                tmpl = f"GST {slab} WB - ONNA"
            else:
                tmpl = f"GST {slab} IGST - ONNA"
            gross_price = bl["unit_price"]
            disc_pct = bl["discount_pct"] or 0
            net_rate = round(gross_price * (1 - disc_pct / 100.0), 4)
            if not disc_pct and bl.get("discount_amount"):
                net_rate = round(gross_price - (bl["discount_amount"] / max(bl["qty"], 1)), 4)
            item = {
                "item_code": bl["fg_code"] or "FG-TEST-001",
                "qty": bl["qty"],
                "price_list_rate": gross_price,
                "rate": net_rate,
                "warehouse": wh,
                "gst_hsn_code": bl["hsn_code"] or "61091000",
                "item_tax_template": tmpl,
            }
            if disc_pct:
                item["discount_percentage"] = disc_pct
            erp_items.append(item)
        cust = body.customer_name or "Walk-in Customer"
        inv_payload = {
            "customer": cust,
            "company": "ONN Apparel",
            "posting_date": "2026-12-16",
            "selling_price_list": "Standard Selling",
            "price_list_currency": "INR",
            "plc_conversion_rate": 1,
            "currency": "INR",
            "conversion_rate": 1,
            "items": erp_items,
            "update_stock": 1,
            "po_no": order.invoice_number,
        }
        if body.customer_gstin:
            inv_payload["billing_address_gstin"] = body.customer_gstin
        if body.customer_state:
            inv_payload["place_of_supply"] = body.customer_state
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", inv_payload))
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("Sales Invoice submit failed:", se)
        order.erpnext_invoice = inv.get("name")
        db.commit()
    except Exception as e:
        print("ERPNext Sales Invoice push failed:", str(e)[:300])

    # Phase 5 — auto e-invoice IRN when enabled (stub until real IRP creds)
    try:
        from ...core.einvoice import get_einvoice_config, generate_irn
        _einv_cfg = get_einvoice_config(db, business_id)
        if _einv_cfg.get("enabled"):
            _fields = generate_irn(order)
            for _k, _v in _fields.items():
                setattr(order, _k, _v)
            db.commit()
    except Exception as _e:
        print("e-invoice generate error:", str(_e)[:200])

    biz = db.query(Business).filter(Business.id == business_id).first()
    tenant_block = {
        "id": business_id,
        "name": getattr(biz, "name", None) or "ONN Apparel",
        "legal_name": getattr(biz, "legal_name", None) or getattr(biz, "name", None) or "ONN Apparel",
        "address": getattr(biz, "address", None) or "",
        "state": getattr(biz, "state", None) or "West Bengal",
        "gstin": getattr(biz, "gst_no", None) or "",
    }
    store_block = {
        "id": body.store_id,
        "name": getattr(st_row, "name", None) or body.store_id,
        "address": getattr(st_row, "address", None) or "",
        "state": getattr(st_row, "state", None) or "West Bengal",
        "gstin": getattr(st_row, "gstin", None) or "",
    }
    # PO4.2 — bump used_count for each applied promo
    try:
        if promos_applied:
            from ...models.pos import POSPromotion as _PP
            for _ap in promos_applied:
                _p = db.query(_PP).filter(_PP.id == _ap["id"]).first()
                if _p:
                    _p.used_count = (_p.used_count or 0) + 1
            db.commit()
    except Exception as _e:
        print("promo used_count bump error:", _e)

    return {
        "success": True, "order_id": order.id, "invoice_number": order.invoice_number,
        "total": b["grand_total"], "taxable": b["taxable_value"],
        "cgst": b["cgst_total"], "sgst": b["sgst_total"], "igst": b["igst_total"],
        "round_off": b["round_off"], "erpnext_invoice": order.erpnext_invoice,
        "einvoice": {
            "irn": order.einvoice_irn, "qr": order.einvoice_qr,
            "status": order.einvoice_status,
            "ack_no": order.einvoice_ack_no,
            "ack_date": order.einvoice_ack_date.isoformat() if order.einvoice_ack_date else None,
        },
        "discount_total": b["discount_total"],
        "lines": b["lines"],
        "tenders": tenders_list,
        "tenant": tenant_block,
        "store": store_block,
        "customer": {
            "name": body.customer_name or "Walk-in Customer",
            "phone": body.customer_phone or "",
            "gstin": body.customer_gstin or "",
            "state": body.customer_state or tenant_block["state"],
        },
        "is_interstate": b["is_interstate"],
    }

# ---------- POS Lookup by barcode or token ----------
@router.get("/fg-unit/lookup/{code}")
def lookup_unit(code: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    unit = db.query(FGUnit).filter(
        FGUnit.business_id == business_id,
        (FGUnit.barcode_id == code) | (FGUnit.scan_token == code)
    ).first()
    if not unit:
        raise HTTPException(404, "Unit not found")
    fg = db.query(MasterFG).filter(MasterFG.id == int(unit.master_fg_id)).first() if unit.master_fg_id else None
    fg_code = fg.fg_code if fg else ""
    # real selling price from ERPNext Item Price (Standard Selling); fallback 0
    from ...core.gst import fetch_erpnext_item_price_sync, fetch_erpnext_hsn, apparel_tax_rate
    price = 0.0
    try:
        from .pricing import resolve_rate_for_unit
        mfid = int(unit.master_fg_id) if unit.master_fg_id else None
        r = resolve_rate_for_unit(db, business_id, mfid, store_id=unit.store_id, price_type="RSP")
        if r is not None:
            price = r
    except Exception:
        pass
    if not price and fg_code:
        price = fetch_erpnext_item_price_sync(fg_code)
    try:
        import asyncio
        hsn = asyncio.run(fetch_erpnext_hsn(fg_code)) if fg_code else "61091000"
    except Exception:
        hsn = "61091000"
    tax_rate = float(apparel_tax_rate(price)) if price else 5.0
    return {
        "barcode_id": unit.barcode_id,
        "status": unit.status,
        "store_id": unit.store_id,
        "fg_code": fg_code,
        "design_name": fg.design_name if fg else "",
        "color": fg.color if fg else "",
        "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
        "unit_price": price,
        "hsn_code": hsn,
        "tax_rate": tax_rate,
    }


# ---------- Current open POS session ----------
@router.get("/pos/session/current")
def current_session(store_id: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    sess = db.query(POSSession).filter(
        POSSession.business_id == business_id,
        POSSession.store_id == store_id,
        POSSession.status == "OPEN"
    ).order_by(POSSession.id.desc()).first()
    if not sess:
        return {"session": None}
    return {"session": {"id": sess.id, "store_id": sess.store_id, "opening_cash": float(sess.opening_cash or 0), "opened_at": sess.opened_at}}


# ---------- POS Return / Exchange ----------
class ReturnIn(BaseModel):
    barcode: str
    store_id: str
    reason: Optional[str] = None
    refund_method: str = "CASH"   # CASH | UPI | CARD | GIFT | STORE_CREDIT
    refund_ref: Optional[str] = None

def _next_credit_note_number(db: Session, business_id: str, store_id: str) -> str:
    """Credit note number from the Document Numbering Scheme (CN doc_type)."""
    from ...core.docnum import next_doc_number
    return next_doc_number(db, business_id, "CN", site_id=store_id)

@router.post("/pos/return")
def pos_return(body: ReturnIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    import asyncio, json as _json
    from ...erpnext.client import erpnext_client

    unit = db.query(FGUnit).filter(
        FGUnit.barcode_id == body.barcode,
        FGUnit.business_id == business_id,
        FGUnit.status == "SOLD"
    ).first()
    if not unit:
        raise HTTPException(400, "Sold unit not found")

    # find most recent PAID order line for this barcode
    orig_line = (db.query(POSOrderLine)
                   .join(POSOrder, POSOrder.id == POSOrderLine.pos_order_id)
                   .filter(POSOrderLine.barcode == body.barcode,
                           POSOrder.business_id == business_id,
                           POSOrder.status == "PAID")
                   .order_by(POSOrder.id.desc()).first())
    orig_order = db.query(POSOrder).filter(POSOrder.id == orig_line.pos_order_id).first() if orig_line else None

    # reverse amounts from original line (or zero if unknown)
    rev_taxable = float(orig_line.line_taxable or 0) if orig_line else 0.0
    rev_cgst = float(orig_line.cgst_amount or 0) if orig_line else 0.0
    rev_sgst = float(orig_line.sgst_amount or 0) if orig_line else 0.0
    rev_igst = float(orig_line.igst_amount or 0) if orig_line else 0.0
    rev_disc = float(orig_line.discount_amount or 0) if orig_line else 0.0
    rev_total = float(orig_line.line_total or 0) if orig_line else 0.0
    # allocate the original order's round_off proportionally to this line so
    # credit note / exchange compares tax-inclusive totals apples-to-apples
    if orig_line and orig_order and float(orig_order.round_off or 0) != 0:
        _sum_lines = float(sum(float(l.line_total or 0) for l in db.query(POSOrderLine).filter(POSOrderLine.pos_order_id == orig_order.id).all()))
        if _sum_lines > 0:
            rev_total = round(rev_total + float(orig_order.round_off or 0) * (float(orig_line.line_total or 0) / _sum_lines), 2)
    hsn = orig_line.hsn_code if orig_line else None
    tax_rate = float(orig_line.tax_rate or 0) if orig_line else 0.0
    fg_code = orig_line.fg_code if orig_line else None

    cn_no = _next_credit_note_number(db, business_id, body.store_id)
    ref_order = POSOrder(
        business_id=business_id, store_id=body.store_id, cashier_id=user.id,
        total_amount=-rev_taxable, paid_amount=-rev_total,
        payment_method=body.refund_method or "RETURN", status="REFUNDED",
        invoice_number=cn_no, channel=(orig_order.channel if orig_order else "STORE"),
        customer_name=(orig_order.customer_name if orig_order else None),
        customer_phone=(orig_order.customer_phone if orig_order else None),
        customer_gstin=(orig_order.customer_gstin if orig_order else None),
        customer_state=(orig_order.customer_state if orig_order else None),
        taxable_value=-rev_taxable, discount_total=-rev_disc,
        cgst_total=-rev_cgst, sgst_total=-rev_sgst, igst_total=-rev_igst,
        round_off=0, grand_total=-rev_total,
        tenders_json=_json.dumps([{"method": body.refund_method or "CASH", "amount": -rev_total, "ref": body.refund_ref}]),
    )
    db.add(ref_order); db.flush()
    db.add(POSOrderLine(
        pos_order_id=ref_order.id, barcode=body.barcode,
        master_fg_id=unit.master_fg_id, unit_price=-(orig_line.unit_price if orig_line else 0),
        qty=1, hsn_code=hsn, tax_rate=tax_rate,
        cgst_amount=-rev_cgst, sgst_amount=-rev_sgst, igst_amount=-rev_igst,
        discount_pct=-(float(orig_line.discount_pct or 0) if orig_line else 0),
        discount_amount=-rev_disc, line_taxable=-rev_taxable, line_total=-rev_total,
        fg_code=fg_code,
        design_name=(orig_line.design_name if orig_line else None),
        color=(orig_line.color if orig_line else None),
        size=(orig_line.size if orig_line else None),
    ))

    unit.status = "IN_STOCK"
    unit.store_id = body.store_id
    db.commit(); db.refresh(ref_order)

    # ERPNext Credit Note push (best-effort)
    erp_cn = None
    try:
        if orig_order and orig_order.erpnext_invoice:
            slab = "12%" if tax_rate >= 12 else "5%"
            intra = (rev_igst == 0)
            tmpl = f"GST {slab} {'WB' if intra else 'IGST'} - ONNA"
            st_row = db.query(Store).filter(Store.id == body.store_id).first()
            wh = (st_row.erpnext_warehouse if st_row and st_row.erpnext_warehouse else None) or "Stores - ONNA"
            cn_payload = {
                "customer": (orig_order.customer_name or "Walk-in Customer"),
                "company": "ONN Apparel",
                "posting_date": "2026-12-16",
                "is_return": 1,
                "return_against": orig_order.erpnext_invoice,
                "selling_price_list": "Standard Selling",
                "price_list_currency": "INR",
                "plc_conversion_rate": 1,
                "currency": "INR",
                "conversion_rate": 1,
                "update_stock": 1,
                "items": [{
                    "item_code": fg_code or "FG-TEST-001",
                    "qty": -1,
                    "price_list_rate": float(orig_line.unit_price) if orig_line else 0,
                    "rate": float(orig_line.line_taxable) if orig_line else 0,
                    "discount_percentage": float(orig_line.discount_pct or 0) if orig_line else 0,
                    "warehouse": wh,
                    "gst_hsn_code": hsn or "61091000",
                    "item_tax_template": tmpl,
                }],
            }
            cn = asyncio.run(erpnext_client.create_doc("Sales Invoice", cn_payload))
            try:
                asyncio.run(erpnext_client.submit_doc("Sales Invoice", cn.get("name")))
            except Exception as se:
                print("Credit Note submit failed:", str(se)[:200])
            erp_cn = cn.get("name")
            ref_order.erpnext_credit_note = erp_cn
            db.commit()
    except Exception as e:
        print("ERPNext Credit Note push failed:", str(e)[:300])

    return {
        "success": True, "barcode": unit.barcode_id, "status": unit.status,
        "credit_note_number": cn_no,
        "refund_taxable": rev_taxable, "refund_cgst": rev_cgst, "refund_sgst": rev_sgst,
        "refund_igst": rev_igst, "refund_total": rev_total,
        "erpnext_credit_note": erp_cn,
        "original_invoice": orig_order.invoice_number if orig_order else None,
    }


# ---------- POS Exchange (PO4.8) ----------
class ExchangeIn(BaseModel):
    store_id: str
    session_id: Optional[int] = None
    original_barcode: str
    new_barcode: str
    refund_method: str = "CASH"
    refund_ref: Optional[str] = None
    tenders: Optional[List[TenderIn]] = None  # tenders for the extra payable (net > 0)
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_gstin: Optional[str] = None
    customer_state: Optional[str] = None

@router.post("/pos/exchange")
def pos_exchange(body: ExchangeIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    """Exchange: return original SOLD unit (credit note) + sell new IN_STOCK unit (invoice).
    Settlement = new_grand_total - original_line_total: extra payable / refund / even."""
    import asyncio, json as _json
    from ...erpnext.client import erpnext_client
    from ...core.gst import compute_bill_breakdown, fetch_erpnext_item_price_sync, DEFAULT_STATE

    # ---- validate original ----
    orig_unit = db.query(FGUnit).filter(
        FGUnit.barcode_id == body.original_barcode, FGUnit.business_id == business_id, FGUnit.status == "SOLD",
    ).first()
    if not orig_unit:
        raise HTTPException(400, "Original barcode is not a SOLD unit")
    orig_line = (db.query(POSOrderLine)
                   .join(POSOrder, POSOrder.id == POSOrderLine.pos_order_id)
                   .filter(POSOrderLine.barcode == body.original_barcode,
                           POSOrder.business_id == business_id,
                           POSOrder.status == "PAID")
                   .order_by(POSOrder.id.desc()).first())
    orig_order = db.query(POSOrder).filter(POSOrder.id == orig_line.pos_order_id).first() if orig_line else None

    # ---- validate new unit ----
    new_unit = db.query(FGUnit).filter(
        FGUnit.barcode_id == body.new_barcode, FGUnit.business_id == business_id,
        FGUnit.status == "IN_STOCK", FGUnit.store_id == body.store_id,
    ).first()
    if not new_unit:
        raise HTTPException(400, f"New unit {body.new_barcode} not IN_STOCK at store {body.store_id}")
    if body.new_barcode == body.original_barcode:
        raise HTTPException(400, "Cannot exchange a unit with itself")
    new_fg = db.query(MasterFG).filter(MasterFG.id == int(new_unit.master_fg_id)).first() if new_unit.master_fg_id else None

    st_row = db.query(Store).filter(Store.id == body.store_id).first()
    store_state = (getattr(st_row, "state", None) if st_row else None) or DEFAULT_STATE

    # ---- return leg amounts ----
    rev_taxable = float(orig_line.line_taxable or 0) if orig_line else 0.0
    rev_cgst = float(orig_line.cgst_amount or 0) if orig_line else 0.0
    rev_sgst = float(orig_line.sgst_amount or 0) if orig_line else 0.0
    rev_igst = float(orig_line.igst_amount or 0) if orig_line else 0.0
    rev_disc = float(orig_line.discount_amount or 0) if orig_line else 0.0
    rev_total = float(orig_line.line_total or 0) if orig_line else 0.0
    # allocate the original order's round_off proportionally to this line so
    # credit note / exchange compares tax-inclusive totals apples-to-apples
    if orig_line and orig_order and float(orig_order.round_off or 0) != 0:
        _sum_lines = float(sum(float(l.line_total or 0) for l in db.query(POSOrderLine).filter(POSOrderLine.pos_order_id == orig_order.id).all()))
        if _sum_lines > 0:
            rev_total = round(rev_total + float(orig_order.round_off or 0) * (float(orig_line.line_total or 0) / _sum_lines), 2)
    hsn_orig = orig_line.hsn_code if orig_line else None
    tax_rate_orig = float(orig_line.tax_rate or 0) if orig_line else 0.0
    fg_code_orig = orig_line.fg_code if orig_line else None

    # ---- new leg price + breakdown ----
    unit_price = 0.0
    if new_fg:
        try:
            from .pricing import resolve_rate_for_unit
            r = resolve_rate_for_unit(db, business_id, new_fg.id, store_id=body.store_id, price_type="RSP")
            if r is not None:
                unit_price = float(r)
        except Exception:
            pass
        if not unit_price and new_fg.fg_code:
            unit_price = float(fetch_erpnext_item_price_sync(new_fg.fg_code) or 0)
    new_payload_line = {
        "barcode_id": body.new_barcode,
        "fg_code": new_fg.fg_code if new_fg else "",
        "design_name": new_fg.design_name if new_fg else "",
        "color": new_fg.color if new_fg else "",
        "size": (getattr(new_fg, "size", None) or "FREE") if new_fg else "FREE",
        "unit_price": unit_price, "qty": 1,
    }
    b_new = compute_bill_breakdown(
        [new_payload_line], store_state=store_state,
        customer_state=body.customer_state or (orig_order.customer_state if orig_order else None),
        customer_gstin=body.customer_gstin or (orig_order.customer_gstin if orig_order else None),
    )
    new_grand = float(b_new["grand_total"])
    net = round(new_grand - rev_total, 2)

    # ---- settlement validation ----
    tenders_list = []
    if net > 0:
        if body.tenders:
            tenders_list = [{"method": t.method, "amount": float(t.amount), "ref": t.ref} for t in body.tenders]
        else:
            tenders_list = [{"method": body.refund_method or "CASH", "amount": net, "ref": body.refund_ref}]
        tsum = sum(t["amount"] for t in tenders_list)
        if abs(tsum - net) > 0.01:
            raise HTTPException(400, f"Tenders sum {tsum} != extra payable {net}")
        direction = "PAID_EXTRA"
    elif net < 0:
        direction = "REFUND"
        tenders_list = [{"method": body.refund_method or "CASH", "amount": -net, "ref": body.refund_ref}]
    else:
        direction = "EVEN"
        tenders_list = []

    # ---- return leg: credit note order ----
    cn_no = _next_credit_note_number(db, business_id, body.store_id)
    ref_order = POSOrder(
        business_id=business_id, store_id=body.store_id, cashier_id=user.id,
        total_amount=-rev_taxable, paid_amount=-rev_total,
        payment_method=body.refund_method or "EXCHANGE", status="REFUNDED",
        invoice_number=cn_no, channel=(orig_order.channel if orig_order else "STORE"),
        customer_name=(body.customer_name or (orig_order.customer_name if orig_order else None)),
        customer_phone=(body.customer_phone or (orig_order.customer_phone if orig_order else None)),
        customer_gstin=(body.customer_gstin or (orig_order.customer_gstin if orig_order else None)),
        customer_state=(body.customer_state or (orig_order.customer_state if orig_order else None)),
        taxable_value=-rev_taxable, discount_total=-rev_disc,
        cgst_total=-rev_cgst, sgst_total=-rev_sgst, igst_total=-rev_igst,
        round_off=0, grand_total=-rev_total,
        tenders_json=_json.dumps([{"method": body.refund_method or "CASH", "amount": -rev_total, "ref": body.refund_ref}]),
    )
    db.add(ref_order); db.flush()
    db.add(POSOrderLine(
        pos_order_id=ref_order.id, barcode=body.original_barcode,
        master_fg_id=orig_unit.master_fg_id, unit_price=-(orig_line.unit_price if orig_line else 0),
        qty=1, hsn_code=hsn_orig, tax_rate=tax_rate_orig,
        cgst_amount=-rev_cgst, sgst_amount=-rev_sgst, igst_amount=-rev_igst,
        discount_pct=-(float(orig_line.discount_pct or 0) if orig_line else 0),
        discount_amount=-rev_disc, line_taxable=-rev_taxable, line_total=-rev_total,
        fg_code=fg_code_orig,
        design_name=(orig_line.design_name if orig_line else None),
        color=(orig_line.color if orig_line else None),
        size=(orig_line.size if orig_line else None),
    ))
    # original unit back in stock at this store
    orig_unit.status = "IN_STOCK"
    orig_unit.store_id = body.store_id

    # ---- new sale leg ----
    inv_no = _next_invoice_number(db, business_id, body.store_id)
    pay_method = tenders_list[0]["method"] if len(tenders_list) == 1 else ("SPLIT" if tenders_list else "EXCHANGE")
    new_order = POSOrder(
        business_id=business_id, store_id=body.store_id, session_id=body.session_id,
        cashier_id=user.id, total_amount=b_new["taxable_value"], paid_amount=new_grand,
        payment_method=pay_method, status="PAID", invoice_number=inv_no, channel="STORE",
        customer_name=(body.customer_name or (orig_order.customer_name if orig_order else None)),
        customer_phone=(body.customer_phone or (orig_order.customer_phone if orig_order else None)),
        customer_gstin=(body.customer_gstin or (orig_order.customer_gstin if orig_order else None)),
        customer_state=(body.customer_state or (orig_order.customer_state if orig_order else None)) or store_state,
        taxable_value=b_new["taxable_value"], discount_total=b_new["discount_total"],
        cgst_total=b_new["cgst_total"], sgst_total=b_new["sgst_total"], igst_total=b_new["igst_total"],
        round_off=b_new["round_off"], grand_total=new_grand,
        tenders_json=_json.dumps(tenders_list),
    )
    db.add(new_order); db.flush()
    new_bl = b_new["lines"][0]
    db.add(POSOrderLine(
        pos_order_id=new_order.id, barcode=body.new_barcode,
        master_fg_id=new_unit.master_fg_id, unit_price=new_bl["unit_price"], qty=1,
        hsn_code=new_bl["hsn_code"], tax_rate=new_bl["tax_rate"],
        cgst_amount=new_bl["cgst_amount"], sgst_amount=new_bl["sgst_amount"], igst_amount=new_bl["igst_amount"],
        discount_pct=new_bl["discount_pct"], discount_amount=new_bl["discount_amount"],
        line_taxable=new_bl["line_taxable"], line_total=new_bl["line_total"],
        fg_code=new_bl["fg_code"], design_name=new_bl["design_name"], color=new_bl["color"], size=new_bl["size"],
    ))
    new_unit.status = "SOLD"
    db.commit(); db.refresh(ref_order); db.refresh(new_order)

    # ---- ERPNext pushes (best-effort) ----
    erp_cn = None
    try:
        if orig_order and orig_order.erpnext_invoice:
            slab = "12%" if tax_rate_orig >= 12 else "5%"
            intra = (rev_igst == 0)
            tmpl = f"GST {slab} {'WB' if intra else 'IGST'} - ONNA"
            wh = (st_row.erpnext_warehouse if st_row and st_row.erpnext_warehouse else None) or "Stores - ONNA"
            cn_payload = {
                "customer": (orig_order.customer_name or "Walk-in Customer"),
                "company": "ONN Apparel", "posting_date": "2026-12-16",
                "is_return": 1, "return_against": orig_order.erpnext_invoice,
                "selling_price_list": "Standard Selling", "price_list_currency": "INR", "plc_conversion_rate": 1,
                "currency": "INR", "conversion_rate": 1, "update_stock": 1,
                "items": [{
                    "item_code": fg_code_orig or "FG-TEST-001", "qty": -1,
                    "price_list_rate": float(orig_line.unit_price) if orig_line else 0,
                    "rate": float(orig_line.line_taxable) if orig_line else 0,
                    "discount_percentage": float(orig_line.discount_pct or 0) if orig_line else 0,
                    "warehouse": wh, "gst_hsn_code": hsn_orig or "61091000", "item_tax_template": tmpl,
                }],
            }
            cn = asyncio.run(erpnext_client.create_doc("Sales Invoice", cn_payload))
            try:
                asyncio.run(erpnext_client.submit_doc("Sales Invoice", cn.get("name")))
            except Exception as se:
                print("Exchange Credit Note submit failed:", str(se)[:200])
            erp_cn = cn.get("name")
            ref_order.erpnext_credit_note = erp_cn
            db.commit()
    except Exception as e:
        print("Exchange ERPNext Credit Note push failed:", str(e)[:300])

    erp_inv = None
    try:
        intra2 = not b_new["is_interstate"]
        rate2 = new_bl["tax_rate"]
        slab2 = "12%" if rate2 >= 12 else "5%"
        tmpl2 = f"GST {slab2} {'WB' if intra2 else 'IGST'} - ONNA"
        wh2 = (st_row.erpnext_warehouse if st_row and st_row.erpnext_warehouse else None) or "Stores - ONNA"
        inv_payload = {
            "customer": (body.customer_name or (orig_order.customer_name if orig_order else None) or "Walk-in Customer"),
            "company": "ONN Apparel", "posting_date": "2026-12-16",
            "selling_price_list": "Standard Selling", "price_list_currency": "INR", "plc_conversion_rate": 1,
            "currency": "INR", "conversion_rate": 1, "update_stock": 1,
            "items": [{
                "item_code": new_bl["fg_code"] or "FG-TEST-001", "qty": 1,
                "price_list_rate": new_bl["unit_price"], "rate": new_bl["line_taxable"],
                "warehouse": wh2, "gst_hsn_code": new_bl["hsn_code"] or "61091000", "item_tax_template": tmpl2,
            }],
        }
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", inv_payload))
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("Exchange Sales Invoice submit failed:", str(se)[:200])
        erp_inv = inv.get("name")
        new_order.erpnext_invoice = erp_inv
        db.commit()
    except Exception as e:
        print("Exchange ERPNext Sales Invoice push failed:", str(e)[:300])

    return {
        "success": True,
        "direction": direction,
        "difference": abs(net),
        "credit_note_number": cn_no,
        "credit_note_order_id": ref_order.id,
        "erpnext_credit_note": erp_cn,
        "new_invoice_number": inv_no,
        "new_order_id": new_order.id,
        "erpnext_invoice": erp_inv,
        "returned": {"barcode": body.original_barcode, "new_status": orig_unit.status, "refund_total": rev_total},
        "sold": {"barcode": body.new_barcode, "status": new_unit.status, "new_grand_total": new_grand},
        "tenders": tenders_list,
    }


@router.get("/pos/transfers")
def list_transfers(status: str | None = None, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    q = db.query(StockTransfer).filter(StockTransfer.business_id == business_id)
    if status:
        q = q.filter(StockTransfer.status == status)
    rows = q.order_by(StockTransfer.id.desc()).limit(100).all()
    return [{
        "id": r.id, "barcode": r.barcode, "from_store_id": r.from_store_id, "to_store_id": r.to_store_id,
        "status": r.status, "scanned_out_at": r.scanned_out_at.isoformat() if r.scanned_out_at else None,
        "scanned_in_at": r.scanned_in_at.isoformat() if r.scanned_in_at else None,
    } for r in rows]
