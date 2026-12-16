from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel
from typing import Optional, List
import io, base64

from ...db.database import get_db
from ...security.auth import get_current_user, current_business_id
from ...models import User, FGUnit, Store, MasterFG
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

class SessionCloseIn(BaseModel):
    session_id: int
    closing_cash: float = 0

@router.post("/pos/session/close")
def session_close(body: SessionCloseIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    sess = db.query(POSSession).filter(POSSession.id == body.session_id, POSSession.business_id == business_id).first()
    if not sess: raise HTTPException(404, "Session not found")
    sess.closing_cash = body.closing_cash
    sess.status = "CLOSED"
    sess.closed_at = func.now()
    db.commit()
    return {"success": True, "session_id": sess.id, "status": "CLOSED"}

# ---------- POS Sale ----------
class SaleLineIn(BaseModel):
    barcode: str
    unit_price: float

class SaleIn(BaseModel):
    store_id: str
    session_id: Optional[int] = None
    offline_id: Optional[str] = None
    payment_method: str = "CASH"
    paid_amount: float = 0
    lines: List[SaleLineIn]

@router.post("/pos/sale")
def pos_sale(body: SaleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    if body.offline_id:
        existing = db.query(POSOrder).filter(POSOrder.offline_id == body.offline_id).first()
        if existing:
            return {"success": True, "duplicate": True, "order_id": existing.id, "erpnext_invoice": existing.erpnext_invoice}

    total = sum(l.unit_price for l in body.lines)
    order = POSOrder(business_id=business_id, store_id=body.store_id, session_id=body.session_id,
                     cashier_id=user.id, offline_id=body.offline_id, total_amount=total,
                     paid_amount=body.paid_amount, payment_method=body.payment_method, status="PAID")
    db.add(order); db.flush()

    for l in body.lines:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == l.barcode, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK").first()
        if not u:
            db.rollback()
            raise HTTPException(400, f"Unit {l.barcode} not available in stock")
        u.status = "SOLD"
        db.add(POSOrderLine(pos_order_id=order.id, barcode=l.barcode, master_fg_id=u.master_fg_id, unit_price=l.unit_price, qty=1))

    db.commit(); db.refresh(order)

    # --- ERPNext bridge: push Sales Invoice ---
    try:
        import asyncio
        from ...erpnext.client import erpnext_client
        # resolve store's mapped ERPNext warehouse
        st_row = db.query(Store).filter(Store.id == body.store_id).first()
        wh = (st_row.erpnext_warehouse if st_row and st_row.erpnext_warehouse else None) or "Stores - ONNA"
        items_payload = []
        for l in body.lines:
            u = db.query(FGUnit).filter(FGUnit.barcode_id == l.barcode).first()
            fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u and u.master_fg_id else None
            item_code = fg.fg_code if fg else "FG-TEST-001"
            items_payload.append({
                "item_code": item_code,
                "qty": 1,
                "rate": l.unit_price,
                "warehouse": wh,
            })
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", {
            "customer": "Walk-in Customer",
            "company": "ONN Apparel",
            "posting_date": "2026-12-15",
            "selling_price_list": "Standard Selling",
            "price_list_currency": "INR",
            "plc_conversion_rate": 1,
            "currency": "INR",
            "conversion_rate": 1,
            "items": items_payload,
            "update_stock": 1,
        }))
        # submit invoice so it posts to GL/stock
        try:
            asyncio.run(erpnext_client.call_method("frappe.client.submit", {"doc": inv}))
        except Exception as se:
            print("Sales Invoice submit failed:", se)
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("Sales Invoice submit failed:", se)
        order.erpnext_invoice = inv.get("name")
        db.commit()
    except Exception as e:
        print("ERPNext Sales Invoice push failed:", e)

    return {"success": True, "order_id": order.id, "total": float(order.total_amount), "erpnext_invoice": order.erpnext_invoice}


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
    price = 0.0
    if fg and getattr(fg, "selling_price", None):
        price = float(fg.selling_price)
    return {
        "barcode_id": unit.barcode_id,
        "status": unit.status,
        "store_id": unit.store_id,
        "fg_code": fg.fg_code if fg else "",
        "design_name": fg.design_name if fg else "",
        "color": fg.color if fg else "",
        "size": (getattr(fg, "size", None) or "FREE") if fg else "FREE",
        "unit_price": price,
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

@router.post("/pos/return")
def pos_return(body: ReturnIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    unit = db.query(FGUnit).filter(
        FGUnit.barcode_id == body.barcode,
        FGUnit.business_id == business_id,
        FGUnit.status == "SOLD"
    ).first()
    if not unit:
        raise HTTPException(400, "Sold unit not found")
    unit.status = "IN_STOCK"
    unit.store_id = body.store_id
    db.add(POSOrder(
        business_id=business_id, store_id=body.store_id, cashier_id=user.id,
        total_amount=0, paid_amount=0, payment_method="RETURN", status="REFUNDED"
    ))
    db.commit()
    return {"success": True, "barcode": unit.barcode_id, "status": unit.status}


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
