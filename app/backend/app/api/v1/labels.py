"""Barcode / QR label generation for FG units.

Endpoints (all JWT-protected, tenant-scoped):
  GET  /api/fg-unit/labels/batch   -> candidate units for the Print Labels UI
  POST /api/fg-unit/labels/pdf     -> PDF (A4 grid, thermal 58/80mm, 50x25mm label)
  POST /api/fg-unit/labels/zpl     -> raw Zebra ZPL (Code128 of barcode_id)
  POST /api/fg-unit/labels/csv     -> CSV for Dymo / Brother / Excel

QR payload in EVERY format == SCAN_BASE_URL + "/s/" + scan_token
(same contract as GET /api/fg-unit/{barcode_id}/qr.png).
"""
from __future__ import annotations

import csv
import io
from datetime import datetime

import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.config import settings
from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["Labels"])


def _scan_base() -> str:
    return (settings.scan_base_url or "https://onnerp.officesofnawnitnihal.com").rstrip("/")


def _qr_payload(unit: FGUnit) -> str:
    return f"{_scan_base()}/s/{unit.scan_token}"


def _company_footer() -> str:
    parts = [getattr(settings, "company_name", "ONN Apparel")]
    gst = getattr(settings, "company_gst", "")
    if gst:
        parts.append(f"GSTIN {gst}")
    return "  |  ".join(parts)


class LabelIn(BaseModel):
    barcode_ids: list[str]
    layout: str = "A4_GRID"  # A4_GRID | THERMAL_58 | THERMAL_80 | LABEL_50X25


def _load_units(db: Session, business_id: str, barcode_ids: list[str]):
    if not barcode_ids:
        raise HTTPException(400, "barcode_ids is empty")
    q = db.query(FGUnit).filter(FGUnit.barcode_id.in_(barcode_ids))
    if business_id != "BIZ-SYS-001":
        q = q.filter(FGUnit.business_id == business_id)
    units = q.all()
    if not units:
        raise HTTPException(404, "No matching units found")
    by_bc = {u.barcode_id: u for u in units}
    return [by_bc[b] for b in barcode_ids if b in by_bc]


def _enrich(db: Session, units: list[FGUnit]):
    fg_ids_num = []
    for u in units:
        if u.master_fg_id and str(u.master_fg_id).isdigit():
            fg_ids_num.append(int(u.master_fg_id))
    fgs = {}
    if fg_ids_num:
        for fg in db.query(MasterFG).filter(MasterFG.id.in_(fg_ids_num)).all():
            fgs[str(fg.id)] = fg
    store_ids = {u.store_id for u in units if u.store_id}
    stores = {}
    if store_ids:
        for s in db.query(Store).filter(Store.id.in_(list(store_ids))).all():
            stores[s.id] = s
    out = []
    for u in units:
        fg = fgs.get(str(u.master_fg_id))
        st = stores.get(u.store_id) if u.store_id else None
        out.append({
            "barcode_id": u.barcode_id,
            "scan_token": u.scan_token,
            "qr_payload": _qr_payload(u),
            "design_name": (fg.design_name if fg else "") or "",
            "color": (fg.color if fg else "") or "",
            "size": (fg.size if fg else "") or "FREE",
            "fg_code": (fg.fg_code if fg else "") or "",
            "source": u.source or "",
            "buyer_order_id": u.buyer_order_id or "",
            "status": u.status or "",
            "warehouse": (st.erpnext_warehouse if st and getattr(st, "erpnext_warehouse", None) else "Master Godown - ONNA"),
        })
    return out


@router.get("/fg-unit/labels/batch")
def label_batch(
    sku: str | None = None,
    order: str | None = None,
    status: str | None = None,
    store: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(FGUnit)
    if business_id != "BIZ-SYS-001":
        q = q.filter(FGUnit.business_id == business_id)
    if status:
        q = q.filter(FGUnit.status == status)
    if store:
        q = q.filter(FGUnit.store_id == store)
    if order:
        q = q.filter(FGUnit.buyer_order_id == order)
    if sku:
        fg_ids = [str(x.id) for x in db.query(MasterFG).filter(MasterFG.fg_code == sku).all()]
        if not fg_ids:
            return {"count": 0, "units": []}
        q = q.filter(FGUnit.master_fg_id.in_(fg_ids))
    units = q.order_by(FGUnit.id.asc()).limit(max(1, min(limit, 1000))).all()
    rows = _enrich(db, units)
    return {"count": len(rows), "units": rows}


def _qr_pil(payload: str):
    q = qrcode.QRCode(border=1, box_size=10)
    q.add_data(payload)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").get_image()


def _draw_label(c, x, y, w, h, row: dict, mm, compact: bool = False):
    from reportlab.lib.utils import ImageReader
    from reportlab.graphics.barcode import code128
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics import renderPDF

    pad = 1.6 * mm
    c.setLineWidth(0.3)
    c.rect(x + 0.5 * mm, y + 0.5 * mm, w - 1 * mm, h - 1 * mm)

    # ---- geometry ----
    # footer strip reserved at bottom (company name/GSTIN)
    footer_h = 3.2 * mm
    # Code128 strip reserved above footer, full inner width
    bc_h = 7.0 * mm if not compact else 5.5 * mm
    bc_y = y + pad + footer_h
    # QR in top-left, square, sized to fit remaining vertical space minus barcode strip
    avail_h = h - 2 * pad - footer_h - bc_h - 1.0 * mm
    qr_side = min(w * 0.42, avail_h) if not compact else min(w * 0.46, avail_h)

    # ---- QR (top-left) ----
    try:
        pil = _qr_pil(row["qr_payload"])
        ir = ImageReader(pil)
        qx = x + pad
        qy = bc_y + bc_h + 0.8 * mm  # sits just above barcode strip, aligned left
        # keep QR inside the label vertically
        if qy + qr_side > y + h - pad:
            qy = y + h - pad - qr_side
        c.drawImage(ir, qx, qy, width=qr_side, height=qr_side, mask="auto")
    except Exception as e:
        c.setFont("Helvetica", 6)
        c.drawString(x + pad, y + h - pad - 6, f"QR ERR: {e}")

    # ---- Code128 of barcode_id (bottom strip, full inner width) ----
    bc_val = (row["barcode_id"] or "").strip()
    if bc_val:
        try:
            inner_w = w - 2 * pad
            bar = code128.Code128(bc_val, barHeight=bc_h - 1.5 * mm, barWidth=0.22 * mm)
            # scale horizontally to fit inner_w if needed
            if bar.width > inner_w and bar.width > 0:
                bar.barWidth = bar.barWidth * (inner_w / bar.width)
            # Code128 widget is not a graphics Shape -> call drawOn directly
            bar.drawOn(c, x + pad, bc_y)
        except Exception as e:
            c.setFont("Helvetica", 5)
            c.drawString(x + pad, bc_y + 1 * mm, f"BC ERR: {e}")

    # ---- text block to the right of QR ----
    tx = x + pad + qr_side + 1.6 * mm
    ty = y + h - pad - 5.0
    c.setFont("Helvetica-Bold", 7 if not compact else 6)
    c.drawString(tx, ty, row["barcode_id"] or "-")
    c.setFont("Helvetica", 6 if not compact else 5.5)
    c.drawString(tx, ty - 2.8 * mm, (row["design_name"] or "-")[:28])
    c.drawString(tx, ty - 5.2 * mm, f"Color: {row['color'] or '-'}  Size: {row['size'] or '-'}")
    if not compact:
        c.drawString(tx, ty - 7.6 * mm, f"SKU: {row['fg_code'] or '-'}")

    # ---- footer ----
    c.setFont("Helvetica", 5)
    c.drawString(x + pad, y + pad, _company_footer()[:110])


@router.post("/fg-unit/labels/pdf")
def labels_pdf(body: LabelIn, db: Session = Depends(get_db),
               business_id: str = Depends(current_business_id)):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    units = _load_units(db, business_id, body.barcode_ids)
    rows = _enrich(db, units)
    layout = (body.layout or "A4_GRID").upper()

    buf = io.BytesIO()
    if layout == "A4_GRID":
        c = canvas.Canvas(buf, pagesize=A4)
        page_w, page_h = A4
        cols, rows_per_page = 3, 8
        margin, gutter = 8 * mm, 3 * mm
        cell_w = (page_w - 2 * margin - (cols - 1) * gutter) / cols
        cell_h = (page_h - 2 * margin - (rows_per_page - 1) * gutter) / rows_per_page
        for idx, r in enumerate(rows):
            col = idx % cols
            row = (idx // cols) % rows_per_page
            if idx > 0 and idx % (cols * rows_per_page) == 0:
                c.showPage()
            x = margin + col * (cell_w + gutter)
            y = page_h - margin - (row + 1) * cell_h - row * gutter
            _draw_label(c, x, y, cell_w, cell_h, r, mm)
        c.save()
    elif layout == "LABEL_50X25":
        c = canvas.Canvas(buf, pagesize=(50 * mm, 25 * mm))
        for i, r in enumerate(rows):
            if i > 0:
                c.showPage()
            _draw_label(c, 0, 0, 50 * mm, 25 * mm, r, mm, compact=True)
        c.save()
    elif layout in ("THERMAL_58", "THERMAL_80"):
        width_mm = 58 if layout == "THERMAL_58" else 80
        c = canvas.Canvas(buf, pagesize=(width_mm * mm, 40 * mm))
        for i, r in enumerate(rows):
            if i > 0:
                c.showPage()
            _draw_label(c, 0, 0, width_mm * mm, 40 * mm, r, mm, compact=True)
        c.save()
    else:
        raise HTTPException(400, f"Unknown layout {layout}")

    buf.seek(0)
    fn = f"labels_{layout.lower()}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@router.post("/fg-unit/labels/zpl")
def labels_zpl(body: LabelIn, db: Session = Depends(get_db),
               business_id: str = Depends(current_business_id)):
    units = _load_units(db, business_id, body.barcode_ids)
    rows = _enrich(db, units)
    chunks = []
    for r in rows:
        bc = (r["barcode_id"] or "").replace('"', '')
        qr = (r["qr_payload"] or "").replace('"', '')
        # ZPL label: 400 x 240 dots (~50 x 30 mm @ 203dpi)
        #   QR (^BQ) top-left, magnification=4 (~24 dots/module -> ~116 dots wide)
        #   Code128 (^BC) across bottom strip, then human-readable id + footer
        zpl = [
            "^XA",
            "^CI28",
            "^PW400", "^LL240",
            # QR top-left: ^BQN,2,mag ; ^FDLA,<payload> (LA = auto mode, alphanumeric)
            # mag=2 -> ~2 dots/module*2 = ~4 dots/module; ~60-char URL ≈ 33 modules ≈ 132 dots wide
            "^FO16,16^BQN,2,2^FDLA," + qr + "^FS",
            # text column starts after QR (~16 + 150 = x=170) to avoid overlap
            "^FO175,20^A0N,22,22^FD" + (r["design_name"] or "FG")[:18] + "^FS",
            "^FO175,50^A0N,18,18^FD" + (r["size"] or "-") + " / " + (r["color"] or "-")[:12] + "^FS",
            "^FO175,78^A0N,18,18^FDSKU " + (r["fg_code"] or "-")[:16] + "^FS",
            # Code128 across the lower strip
            "^FO20,140^BCN,70,N,N,N^FD" + bc + "^FS",
            # human-readable id below barcode + footer
            "^FO20,218^A0N,20,20^FD" + bc + "^FS",
            "^FO200,220^A0N,14,14^FD" + _company_footer()[:34] + "^FS",
            "^XZ",
        ]
        chunks.append("\n".join(zpl))
    payload = ("\n\n".join(chunks)) + "\n"
    return StreamingResponse(io.BytesIO(payload.encode("utf-8")), media_type="text/plain",
                             headers={"Content-Disposition": 'attachment; filename="labels.zpl"'})


@router.post("/fg-unit/labels/csv")
def labels_csv(body: LabelIn, db: Session = Depends(get_db),
               business_id: str = Depends(current_business_id)):
    units = _load_units(db, business_id, body.barcode_ids)
    rows = _enrich(db, units)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["barcode_id", "design_name", "color", "size", "fg_code", "source",
                "buyer_order_id", "status", "warehouse", "scan_url"])
    for r in rows:
        w.writerow([r["barcode_id"], r["design_name"], r["color"], r["size"], r["fg_code"],
                    r["source"], r["buyer_order_id"], r["status"], r["warehouse"], r["qr_payload"]])
    buf.seek(0)
    return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8")), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="labels.csv"'})
