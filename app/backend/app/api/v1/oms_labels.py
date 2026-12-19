"""OMS-4 — Order-level documents: shipping label, packing slip, channel invoice, bulk print.

Reuses labels.py primitives (qrcode, reportlab canvas, code128) + GST engine
(compute_bill_breakdown) + document_numbering + ERPNext Sales Invoice push.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from typing import Optional

import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import Business, MasterFG, Store
from ...models.pos import MarketplaceOrder, MarketplaceOrderLine
from ...security.auth import get_current_user, current_business_id
from ...core.gst import compute_bill_breakdown, DEFAULT_STATE, DEFAULT_HSN
from ...core.docnum import next_doc_number

router = APIRouter(prefix="/api/oms", tags=["OMS Labels"])


# ---------- helpers ----------
def _order(db: Session, business_id: str, order_id: int) -> MarketplaceOrder:
    o = db.query(MarketplaceOrder).filter(
        MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id,
    ).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    if not o.order_barcode:
        ext = o.external_order_id or f"ORD-{o.id}"
        o.order_barcode = f"{o.channel}:{ext}"
        o.order_qr = o.order_barcode
        db.commit()
    return o


def _lines(db: Session, o: MarketplaceOrder) -> list[MarketplaceOrderLine]:
    return db.query(MarketplaceOrderLine).filter(MarketplaceOrderLine.order_id == o.id).all()


def _qr_img(payload: str, box: int = 6):
    q = qrcode.QRCode(border=1, box_size=box)
    q.add_data(payload or "")
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB")


def _draw_code128(c, value: str, x, y, w_mm, h_mm, mm):
    from reportlab.graphics.barcode import code128
    if not value:
        return
    bar = code128.Code128(value, barHeight=h_mm * mm, barWidth=0.22 * mm)
    bar.drawOn(c, x, y)


def _company_footer(db: Session, business_id: str) -> str:
    b = db.query(Business).filter(Business.id == business_id).first()
    if not b:
        return ""
    nm = getattr(b, "legal_name", None) or getattr(b, "name", None) or "ONN Apparel"
    gst = getattr(b, "gst_no", None) or ""
    return f"{nm}" + (f" · GSTIN {gst}" if gst else "")


def _buyer_block(o: MarketplaceOrder) -> str:
    parts = []
    if o.buyer_name: parts.append(o.buyer_name)
    if o.buyer_phone: parts.append(o.buyer_phone)
    if o.shipping_address: parts.append(o.shipping_address.replace("\n", ", "))
    if o.buyer_state: parts.append(o.buyer_state)
    if o.buyer_gstin: parts.append(f"GSTIN {o.buyer_gstin}")
    return "\n".join(parts) or "(no buyer details)"


# ---------- SHIPPING LABEL (4x6 thermal) ----------
def _shipping_label_bytes(db: Session, business_id: str, o: MarketplaceOrder) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    W, H = 4 * 25.4 * mm, 6 * 25.4 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(6 * mm, H - 10 * mm, f"{o.channel} · {o.external_order_id or ('ORD-' + str(o.id))}")
    _draw_code128(c, o.order_barcode or "", 6 * mm, H - 20 * mm, W - 12 * mm, 10, mm)
    y = H - 30 * mm
    if o.awb:
        c.setFont("Helvetica", 8)
        c.drawString(6 * mm, y + 2 * mm, f"AWB: {o.awb}" + (f" ({o.courier_name})" if o.courier_name else ""))
        _draw_code128(c, o.awb, 6 * mm, y - 10 * mm, W - 12 * mm, 9, mm)
        y -= 20 * mm
    else:
        c.setFont("Helvetica-Oblique", 7)
        c.drawString(6 * mm, y + 2 * mm, "(AWB pending — assign courier/AWB)")
        y -= 8 * mm
    c.setFont("Helvetica", 8)
    for line in _buyer_block(o).split("\n"):
        if y < 14 * mm: break
        c.drawString(6 * mm, y, line[:64]); y -= 4 * mm
    c.setFont("Helvetica", 6)
    c.drawString(6 * mm, 5 * mm, _company_footer(db, business_id)[:70])
    c.showPage(); c.save()
    return buf.getvalue()


@router.get("/orders/{order_id}/shipping-label.pdf")
def shipping_label_pdf(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import portrait
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader

    o = _order(db, business_id, order_id)
    buf = io.BytesIO()
    W, H = 4 * 25.4 * mm, 6 * 25.4 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))

    # header: order ref + barcode
    c.setFont("Helvetica-Bold", 11)
    c.drawString(6 * mm, H - 10 * mm, f"{o.channel} · {o.external_order_id or ('ORD-' + str(o.id))}")
    _draw_code128(c, o.order_barcode or "", 6 * mm, H - 20 * mm, W - 12 * mm, 10, mm)

    # AWB barcode if present
    y = H - 30 * mm
    if o.awb:
        c.setFont("Helvetica", 8)
        c.drawString(6 * mm, y + 2 * mm, f"AWB: {o.awb}" + (f" ({o.courier_name})" if o.courier_name else ""))
        _draw_code128(c, o.awb, 6 * mm, y - 10 * mm, W - 12 * mm, 9, mm)
        y -= 20 * mm
    else:
        c.setFont("Helvetica-Oblique", 7)
        c.drawString(6 * mm, y + 2 * mm, "(AWB pending — assign courier/AWB)")
        y -= 8 * mm

    # buyer address block
    c.setFont("Helvetica", 8)
    for line in _buyer_block(o).split("\n"):
        if y < 14 * mm:
            break
        c.drawString(6 * mm, y, line[:64])
        y -= 4 * mm

    # footer
    c.setFont("Helvetica", 6)
    c.drawString(6 * mm, 5 * mm, _company_footer(db, business_id)[:70])
    c.showPage(); c.save(); buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="shipping-label-{o.id}.pdf"'})


# ---------- PACKING SLIP (A4) ----------
@router.get("/orders/{order_id}/packing-slip.pdf")
def packing_slip_pdf(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    o = _order(db, business_id, order_id)
    lines = _lines(db, o)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    c.setFont("Helvetica-Bold", 15)
    c.drawString(15 * mm, H - 18 * mm, "PACKING SLIP")
    c.setFont("Helvetica", 9)
    c.drawString(15 * mm, H - 26 * mm, f"Channel: {o.channel}  |  External Order: {o.external_order_id or ('ORD-' + str(o.id))}")
    _draw_code128(c, o.order_barcode or "", 15 * mm, H - 40 * mm, 80 * mm, 8, mm)

    # buyer + ship-from
    c.setFont("Helvetica-Bold", 9); c.drawString(15 * mm, H - 55 * mm, "SHIP TO")
    c.setFont("Helvetica", 9)
    y = H - 62 * mm
    for ln in _buyer_block(o).split("\n"):
        c.drawString(15 * mm, y, ln[:70]); y -= 5 * mm
    c.setFont("Helvetica", 8)
    c.drawString(120 * mm, H - 55 * mm, f"Ship-from: {o.allocated_store_id or 'TBD'}")

    # line items table
    y -= 4 * mm
    c.setFont("Helvetica-Bold", 9)
    cols = [15, 90, 140, 165, 185]  # mm x-positions
    for x, t in zip(cols, ["SKU", "Design/Colour", "Size", "Qty", "Price"]):
        c.drawString(x * mm, y, t)
    y -= 5 * mm
    c.setFont("Helvetica", 8)
    for l in lines:
        if y < 30 * mm:
            c.showPage(); y = H - 20 * mm; c.setFont("Helvetica", 8)
        c.drawString(cols[0] * mm, y, (l.sku or "")[:18])
        c.drawString(cols[1] * mm, y, f"{(l.design_name or '')[:12]}/{(l.color or '')[:8]}")
        c.drawString(cols[2] * mm, y, (l.size or "")[:6])
        c.drawString(cols[3] * mm, y, str(l.qty or 0))
        c.drawString(cols[4] * mm, y, f"Rs {float(l.unit_price or 0):.2f}")
        y -= 4.5 * mm

    c.setFont("Helvetica", 7)
    c.drawString(15 * mm, 10 * mm, _company_footer(db, business_id)[:120])
    c.showPage(); c.save(); buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="packing-slip-{o.id}.pdf"'})


# ---------- CHANNEL INVOICE (GST) ----------
@router.get("/orders/{order_id}/channel-invoice.pdf")
def channel_invoice_pdf(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    o = _order(db, business_id, order_id)
    lines = _lines(db, o)

    # resolve store state (ship-from) for GST intra/inter
    st = db.query(Store).filter(Store.id == o.allocated_store_id).first() if o.allocated_store_id else None
    store_state = (getattr(st, "state", None) if st else None) or DEFAULT_STATE
    payload_lines = []
    for l in lines:
        payload_lines.append({
            "barcode_id": f"OMS-{o.id}-{l.id}",
            "fg_code": l.sku or "",
            "design_name": l.design_name or "", "color": l.color or "", "size": l.size or "",
            "unit_price": float(l.unit_price or 0), "qty": int(l.qty or 1),
        })
    b = compute_bill_breakdown(payload_lines, store_state=store_state,
                               customer_state=o.buyer_state, customer_gstin=o.buyer_gstin)
    try:
        inv_no = next_doc_number(db, business_id, "INVOICE")
    except Exception:
        inv_no = f"OMS-INV-{o.id}"

    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=A4); W, H = A4
    c.setFont("Helvetica-Bold", 14); c.drawString(15 * mm, H - 18 * mm, "TAX INVOICE (CHANNEL)")
    c.setFont("Helvetica", 9)
    c.drawString(15 * mm, H - 25 * mm, f"Invoice No: {inv_no}")
    c.drawString(15 * mm, H - 30 * mm, f"Channel: {o.channel} | Order: {o.external_order_id or ('ORD-'+str(o.id))}")
    c.drawString(15 * mm, H - 35 * mm, f"Buyer: {o.buyer_name or ''} | GSTIN: {o.buyer_gstin or '-'} | State: {o.buyer_state or '-'}")

    y = H - 48 * mm
    c.setFont("Helvetica-Bold", 9)
    for x, t in zip([15, 95, 130, 160, 185], ["SKU", "Design/Colour", "Size", "Qty", "Line Total (Rs)"]):
        c.drawString(x * mm, y, t)
    y -= 5 * mm; c.setFont("Helvetica", 8)
    for bl in b["lines"]:
        c.drawString(15 * mm, y, (bl["fg_code"] or "")[:18])
        c.drawString(95 * mm, y, f"{(bl['design_name'] or '')[:12]}/{(bl['color'] or '')[:8]}")
        c.drawString(130 * mm, y, (bl["size"] or "")[:6])
        c.drawString(160 * mm, y, str(bl["qty"]))
        c.drawString(185 * mm, y, f"{float(bl['line_total']):.2f}")
        y -= 4.5 * mm

    y -= 6 * mm
    c.setFont("Helvetica", 9)
    for label, val in [
        ("Taxable Value", b["taxable_value"]),
        ("CGST", b["cgst_total"]), ("SGST", b["sgst_total"]), ("IGST", b["igst_total"]),
        ("Round-off", b["round_off"]), ("Grand Total", b["grand_total"]),
    ]:
        c.drawString(120 * mm, y, label); c.drawRightString(195 * mm, y, f"Rs {float(val):.2f}"); y -= 5 * mm

    c.setFont("Helvetica", 7)
    c.drawString(15 * mm, 10 * mm, _company_footer(db, business_id)[:120])
    c.showPage(); c.save(); buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="channel-invoice-{o.id}.pdf"'})


# ---------- MANIFEST ----------
@router.get("/orders/{order_id}/manifest")
def manifest(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    o = _order(db, business_id, order_id)
    return {
        "order_id": o.id, "order_barcode": o.order_barcode,
        "channel": o.channel, "external_order_id": o.external_order_id,
        "buyer_name": o.buyer_name, "awb": o.awb, "courier_name": o.courier_name,
        "ship_from": o.allocated_store_id, "manifest_date": datetime.now().date().isoformat(),
    }


# ---------- BULK PRINT (ZIP) ----------
class BulkPrintIn(BaseModel):
    order_ids: list[int]
    doc_type: str = "packing-slip"  # packing-slip | shipping-label | channel-invoice | order-qr


@router.post("/orders/bulk-print")
def bulk_print(body: BulkPrintIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    if not body.order_ids:
        raise HTTPException(400, "order_ids required")
    dt = (body.doc_type or "packing-slip").lower()
    if dt not in ("packing-slip", "shipping-label", "channel-invoice", "order-qr"):
        raise HTTPException(400, "doc_type must be packing-slip|shipping-label|channel-invoice|order-qr")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        for oid in body.order_ids:
            try:
                o = _order(db, business_id, oid)
            except HTTPException:
                continue
            if dt == "order-qr":
                img = _qr_img(o.order_qr or o.order_barcode or str(o.id))
                b = io.BytesIO(); img.save(b, format="PNG"); zf.writestr(f"order-{oid}-qr.png", b.getvalue())
            elif dt == "packing-slip":
                zf.writestr(f"packing-slip-{oid}.pdf", _packing_slip_bytes(db, business_id, o))
            elif dt == "shipping-label":
                zf.writestr(f"shipping-label-{oid}.pdf", _shipping_label_bytes_simple(db, business_id, o))
            else:
                zf.writestr(f"channel-invoice-{oid}.pdf", _channel_invoice_bytes(db, business_id, o))
    zbuf.seek(0)
    return StreamingResponse(zbuf, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="oms-{dt}-{datetime.now().strftime("%Y%m%d%H%M%S")}.zip"'})


# ---------- internal bytes builders for bulk-print (reuse the same drawing logic) ----------
def _shipping_label_bytes_simple(db: Session, business_id: str, o: MarketplaceOrder) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    W, H = 4 * 25.4 * mm, 6 * 25.4 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(6 * mm, H - 10 * mm, f"{o.channel} · {o.external_order_id or ('ORD-' + str(o.id))}")
    _draw_code128(c, o.order_barcode or "", 6 * mm, H - 20 * mm, W - 12 * mm, 10, mm)
    y = H - 30 * mm
    if o.awb:
        c.setFont("Helvetica", 8)
        c.drawString(6 * mm, y + 2 * mm, f"AWB: {o.awb}" + (f" ({o.courier_name})" if o.courier_name else ""))
        _draw_code128(c, o.awb, 6 * mm, y - 10 * mm, W - 12 * mm, 9, mm)
        y -= 20 * mm
    else:
        y -= 8 * mm
    c.setFont("Helvetica", 8)
    for line in _buyer_block(o).split("\n"):
        if y < 14 * mm: break
        c.drawString(6 * mm, y, line[:64]); y -= 4 * mm
    c.setFont("Helvetica", 6)
    c.drawString(6 * mm, 5 * mm, _company_footer(db, business_id)[:70])
    c.showPage(); c.save()
    return buf.getvalue()


def _packing_slip_bytes(db: Session, business_id: str, o: MarketplaceOrder) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    lines = _lines(db, o)
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=A4); W, H = A4
    c.setFont("Helvetica-Bold", 15); c.drawString(15 * mm, H - 18 * mm, "PACKING SLIP")
    c.setFont("Helvetica", 9)
    c.drawString(15 * mm, H - 26 * mm, f"Channel: {o.channel}  |  External Order: {o.external_order_id or ('ORD-' + str(o.id))}")
    _draw_code128(c, o.order_barcode or "", 15 * mm, H - 40 * mm, 80 * mm, 8, mm)
    c.setFont("Helvetica-Bold", 9); c.drawString(15 * mm, H - 55 * mm, "SHIP TO")
    c.setFont("Helvetica", 9); y = H - 62 * mm
    for ln in _buyer_block(o).split("\n"):
        c.drawString(15 * mm, y, ln[:70]); y -= 5 * mm
    c.setFont("Helvetica", 8); c.drawString(120 * mm, H - 55 * mm, f"Ship-from: {o.allocated_store_id or 'TBD'}")
    y -= 4 * mm; c.setFont("Helvetica-Bold", 9)
    cols = [15, 90, 140, 165, 185]
    for x, t in zip(cols, ["SKU", "Design/Colour", "Size", "Qty", "Price"]):
        c.drawString(x * mm, y, t)
    y -= 5 * mm; c.setFont("Helvetica", 8)
    for l in lines:
        if y < 30 * mm: c.showPage(); y = H - 20 * mm; c.setFont("Helvetica", 8)
        c.drawString(cols[0] * mm, y, (l.sku or "")[:18])
        c.drawString(cols[1] * mm, y, f"{(l.design_name or '')[:12]}/{(l.color or '')[:8]}")
        c.drawString(cols[2] * mm, y, (l.size or "")[:6])
        c.drawString(cols[3] * mm, y, str(l.qty or 0))
        c.drawString(cols[4] * mm, y, f"Rs {float(l.unit_price or 0):.2f}")
        y -= 4.5 * mm
    c.setFont("Helvetica", 7); c.drawString(15 * mm, 10 * mm, _company_footer(db, business_id)[:120])
    c.showPage(); c.save()
    return buf.getvalue()


def _channel_invoice_bytes(db: Session, business_id: str, o: MarketplaceOrder) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    lines = _lines(db, o)
    st = db.query(Store).filter(Store.id == o.allocated_store_id).first() if o.allocated_store_id else None
    store_state = (getattr(st, "state", None) if st else None) or DEFAULT_STATE
    payload_lines = [{
        "barcode_id": f"OMS-{o.id}-{l.id}", "fg_code": l.sku or "",
        "design_name": l.design_name or "", "color": l.color or "", "size": l.size or "",
        "unit_price": float(l.unit_price or 0), "qty": int(l.qty or 1),
    } for l in lines]
    b = compute_bill_breakdown(payload_lines, store_state=store_state,
                               customer_state=o.buyer_state, customer_gstin=o.buyer_gstin)
    try:
        inv_no = next_doc_number(db, business_id, "INVOICE")
    except Exception:
        inv_no = f"OMS-INV-{o.id}"
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=A4); W, H = A4
    c.setFont("Helvetica-Bold", 14); c.drawString(15 * mm, H - 18 * mm, "TAX INVOICE (CHANNEL)")
    c.setFont("Helvetica", 9)
    c.drawString(15 * mm, H - 25 * mm, f"Invoice No: {inv_no}")
    c.drawString(15 * mm, H - 30 * mm, f"Channel: {o.channel} | Order: {o.external_order_id or ('ORD-'+str(o.id))}")
    c.drawString(15 * mm, H - 35 * mm, f"Buyer: {o.buyer_name or ''} | GSTIN: {o.buyer_gstin or '-'} | State: {o.buyer_state or '-'}")
    y = H - 48 * mm; c.setFont("Helvetica-Bold", 9)
    for x, t in zip([15, 95, 130, 160, 185], ["SKU", "Design/Colour", "Size", "Qty", "Line Total (Rs)"]):
        c.drawString(x * mm, y, t)
    y -= 5 * mm; c.setFont("Helvetica", 8)
    for bl in b["lines"]:
        c.drawString(15 * mm, y, (bl["fg_code"] or "")[:18])
        c.drawString(95 * mm, y, f"{(bl['design_name'] or '')[:12]}/{(bl['color'] or '')[:8]}")
        c.drawString(130 * mm, y, (bl["size"] or "")[:6])
        c.drawString(160 * mm, y, str(bl["qty"]))
        c.drawString(185 * mm, y, f"{float(bl['line_total']):.2f}")
        y -= 4.5 * mm
    y -= 6 * mm; c.setFont("Helvetica", 9)
    for label, val in [("Taxable Value", b["taxable_value"]), ("CGST", b["cgst_total"]),
                       ("SGST", b["sgst_total"]), ("IGST", b["igst_total"]),
                       ("Round-off", b["round_off"]), ("Grand Total", b["grand_total"])]:
        c.drawString(120 * mm, y, label); c.drawRightString(195 * mm, y, f"Rs {float(val):.2f}"); y -= 5 * mm
    c.setFont("Helvetica", 7); c.drawString(15 * mm, 10 * mm, _company_footer(db, business_id)[:120])
    c.showPage(); c.save()
    return buf.getvalue()


# ---------- OMS-10: push channel invoice to ERPNext (Sales Invoice, submitted) ----------
@router.post("/orders/{order_id}/post-invoice")
def post_invoice_erpnext(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Push the OMS channel invoice to ERPNext as a submitted Sales Invoice."""
    import asyncio
    from ...erpnext.client import erpnext_client

    o = _order(db, business_id, order_id)
    lines = _lines(db, o)
    if not lines:
        raise HTTPException(400, "Order has no lines")

    # customer: ensure exists, fallback to Walk-in
    erp_customer = o.buyer_name or "Walk-in Customer"
    try:
        existing = asyncio.run(erpnext_client.get_list("Customer", fields=["name"], filters={"name": erp_customer}, limit=1))
        if not existing:
            try:
                asyncio.run(erpnext_client.create_doc("Customer", {
                    "customer_name": erp_customer, "customer_group": "Retail", "territory": "All Territories",
                }))
            except Exception:
                erp_customer = "Walk-in Customer"
    except Exception:
        erp_customer = "Walk-in Customer"

    st = db.query(Store).filter(Store.id == o.allocated_store_id).first() if o.allocated_store_id else None
    store_state = (getattr(st, "state", None) if st else None) or DEFAULT_STATE
    is_inter = bool(o.buyer_state and o.buyer_state.strip().lower() != store_state.strip().lower())

    items = []
    for l in lines:
        rate = float(l.unit_price or 0)
        from ...core.gst import apparel_tax_rate
        tax_rate = float(apparel_tax_rate(rate))
        slab = "12%" if tax_rate >= 12 else "5%"
        tmpl = f"GST {slab} {'IGST' if is_inter else 'WB'} - ONNA"
        wh = (getattr(st, "erpnext_warehouse", None) if st else None) or "Stores - ONNA"
        items.append({
            "item_code": l.sku or "FG-TEST-001", "qty": int(l.qty or 1),
            "price_list_rate": rate, "rate": rate,
            "warehouse": wh, "gst_hsn_code": DEFAULT_HSN, "item_tax_template": tmpl,
        })
    payload = {
        "customer": erp_customer,
        "company": "ONN Apparel", "posting_date": datetime.now().date().isoformat(),
        "selling_price_list": "Standard Selling", "price_list_currency": "INR", "plc_conversion_rate": 1,
        "currency": "INR", "conversion_rate": 1, "update_stock": 1,
        "items": items,
    }
    erp_inv = None
    try:
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", payload))
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("OMS invoice submit failed:", str(se)[:200])
        erp_inv = inv.get("name")
    except Exception as e:
        raise HTTPException(400, f"ERPNext Sales Invoice push failed: {str(e)[:200]}")
    return {"success": True, "order_id": o.id, "erpnext_invoice": erp_inv}


# ---------- OMS-10: push channel invoice to ERPNext (Sales Invoice, submitted) ----------
@router.post("/orders/{order_id}/post-invoice")
def post_invoice_erpnext(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Push the OMS channel invoice to ERPNext as a submitted Sales Invoice."""
    import asyncio
    from ...erpnext.client import erpnext_client

    o = _order(db, business_id, order_id)
    lines = _lines(db, o)
    if not lines:
        raise HTTPException(400, "Order has no lines")

    # customer: ensure exists, fallback to Walk-in
    erp_customer = o.buyer_name or "Walk-in Customer"
    try:
        existing = asyncio.run(erpnext_client.get_list("Customer", fields=["name"], filters={"name": erp_customer}, limit=1))
        if not existing:
            try:
                asyncio.run(erpnext_client.create_doc("Customer", {
                    "customer_name": erp_customer, "customer_group": "Retail", "territory": "All Territories",
                }))
            except Exception:
                erp_customer = "Walk-in Customer"
    except Exception:
        erp_customer = "Walk-in Customer"

    st = db.query(Store).filter(Store.id == o.allocated_store_id).first() if o.allocated_store_id else None
    store_state = (getattr(st, "state", None) if st else None) or DEFAULT_STATE
    is_inter = bool(o.buyer_state and o.buyer_state.strip().lower() != store_state.strip().lower())

    items = []
    for l in lines:
        rate = float(l.unit_price or 0)
        from ...core.gst import apparel_tax_rate
        tax_rate = float(apparel_tax_rate(rate))
        slab = "12%" if tax_rate >= 12 else "5%"
        tmpl = f"GST {slab} {'IGST' if is_inter else 'WB'} - ONNA"
        wh = (getattr(st, "erpnext_warehouse", None) if st else None) or "Stores - ONNA"
        items.append({
            "item_code": l.sku or "FG-TEST-001", "qty": int(l.qty or 1),
            "price_list_rate": rate, "rate": rate,
            "warehouse": wh, "gst_hsn_code": DEFAULT_HSN, "item_tax_template": tmpl,
        })
    payload = {
        "customer": erp_customer,
        "company": "ONN Apparel", "posting_date": datetime.now().date().isoformat(),
        "selling_price_list": "Standard Selling", "price_list_currency": "INR", "plc_conversion_rate": 1,
        "currency": "INR", "conversion_rate": 1, "update_stock": 1,
        "items": items,
    }
    erp_inv = None
    try:
        inv = asyncio.run(erpnext_client.create_doc("Sales Invoice", payload))
        try:
            asyncio.run(erpnext_client.submit_doc("Sales Invoice", inv.get("name")))
        except Exception as se:
            print("OMS invoice submit failed:", str(se)[:200])
        erp_inv = inv.get("name")
    except Exception as e:
        raise HTTPException(400, f"ERPNext Sales Invoice push failed: {str(e)[:200]}")
    return {"success": True, "order_id": o.id, "erpnext_invoice": erp_inv}
