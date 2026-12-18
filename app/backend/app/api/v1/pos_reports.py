"""Shipping-ready POS reports: daily sales, GST summary (GSTR-1), HSN summary, shift X/Z report."""
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import POSOrder, POSOrderLine, POSSession, Store
from ...security.auth import current_business_id

router = APIRouter(prefix="/api", tags=["POS Reports"])


def _parse_date(s: str | None, default: date) -> date:
    if not s:
        return default
    try:
        return datetime.fromisoformat(s).date()
    except Exception:
        return default


def _range(filters):
    today = date.today()
    d_from = _parse_date(filters.get("date_from"), today)
    d_to = _parse_date(filters.get("date_to"), today)
    start = datetime.combine(d_from, datetime.min.time())
    end = datetime.combine(d_to, datetime.max.time())
    return start, end


@router.get("/pos/reports/sales-daily")
def report_sales_daily(
    date_from: Optional[str] = None, date_to: Optional[str] = None,
    store_id: Optional[str] = None,
    db: Session = Depends(get_db), business_id: str = Depends(current_business_id),
):
    start, end = _range({"date_from": date_from, "date_to": date_to})
    q = db.query(POSOrder).filter(
        POSOrder.business_id == business_id,
        POSOrder.created_at >= start, POSOrder.created_at <= end,
    )
    if store_id:
        q = q.filter(POSOrder.store_id == store_id)
    orders = q.order_by(POSOrder.created_at.asc()).all()

    paid = [o for o in orders if o.status == "PAID"]
    refunded = [o for o in orders if o.status == "REFUNDED"]

    def _sum(lst, attr):
        return float(sum(float(getattr(o, attr) or 0) for o in lst))

    # tender totals from tenders_json
    import json
    tender_totals = {}
    for o in orders:
        try:
            for t in json.loads(o.tenders_json or "[]"):
                m = (t.get("method") or "CASH").upper()
                tender_totals[m] = tender_totals.get(m, 0) + float(t.get("amount") or 0)
        except Exception:
            pass

    return {
        "date_from": start.date().isoformat(),
        "date_to": end.date().isoformat(),
        "store_id": store_id,
        "order_count_paid": len(paid),
        "order_count_refunded": len(refunded),
        "taxable_value": _sum(paid, "taxable_value") + _sum(refunded, "taxable_value"),
        "discount_total": _sum(paid, "discount_total") + _sum(refunded, "discount_total"),
        "cgst_total": _sum(paid, "cgst_total") + _sum(refunded, "cgst_total"),
        "sgst_total": _sum(paid, "sgst_total") + _sum(refunded, "sgst_total"),
        "igst_total": _sum(paid, "igst_total") + _sum(refunded, "igst_total"),
        "round_off": _sum(paid, "round_off") + _sum(refunded, "round_off"),
        "grand_total": _sum(paid, "grand_total") + _sum(refunded, "grand_total"),
        "tender_totals": tender_totals,
        "orders": [{
            "id": o.id, "invoice_number": o.invoice_number, "store_id": o.store_id,
            "status": o.status, "grand_total": float(o.grand_total or 0),
            "cgst": float(o.cgst_total or 0), "sgst": float(o.sgst_total or 0), "igst": float(o.igst_total or 0),
            "created_at": o.created_at.isoformat() if o.created_at else None,
            "erpnext_invoice": o.erpnext_invoice,
        } for o in orders],
    }


@router.get("/pos/reports/gst-summary")
def report_gst_summary(
    date_from: Optional[str] = None, date_to: Optional[str] = None,
    db: Session = Depends(get_db), business_id: str = Depends(current_business_id),
):
    start, end = _range({"date_from": date_from, "date_to": date_to})
    rows = (db.query(POSOrderLine)
              .join(POSOrder, POSOrder.id == POSOrderLine.pos_order_id)
              .filter(POSOrder.business_id == business_id,
                      POSOrder.created_at >= start, POSOrder.created_at <= end,
                      POSOrder.status.in_(["PAID", "REFUNDED"]))
              .all())

    by_rate = {}
    for r in rows:
        rate = float(r.tax_rate or 0)
        key = f"{rate:g}%"
        b = by_rate.setdefault(key, {"rate": rate, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0, "count": 0})
        b["taxable"] += float(r.line_taxable or 0)
        b["cgst"] += float(r.cgst_amount or 0)
        b["sgst"] += float(r.sgst_amount or 0)
        b["igst"] += float(r.igst_amount or 0)
        b["count"] += int(r.qty or 0)

    return {
        "date_from": start.date().isoformat(),
        "date_to": end.date().isoformat(),
        "by_rate": list(by_rate.values()),
        "totals": {
            "taxable": sum(v["taxable"] for v in by_rate.values()),
            "cgst": sum(v["cgst"] for v in by_rate.values()),
            "sgst": sum(v["sgst"] for v in by_rate.values()),
            "igst": sum(v["igst"] for v in by_rate.values()),
        },
    }


@router.get("/pos/reports/hsn-summary")
def report_hsn_summary(
    date_from: Optional[str] = None, date_to: Optional[str] = None,
    db: Session = Depends(get_db), business_id: str = Depends(current_business_id),
):
    start, end = _range({"date_from": date_from, "date_to": date_to})
    rows = (db.query(POSOrderLine)
              .join(POSOrder, POSOrder.id == POSOrderLine.pos_order_id)
              .filter(POSOrder.business_id == business_id,
                      POSOrder.created_at >= start, POSOrder.created_at <= end,
                      POSOrder.status.in_(["PAID", "REFUNDED"]))
              .all())

    by_hsn = {}
    for r in rows:
        hsn = r.hsn_code or "UNSPECIFIED"
        b = by_hsn.setdefault(hsn, {"hsn_code": hsn, "qty": 0, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0, "total_tax": 0.0})
        b["qty"] += int(r.qty or 0)
        b["taxable"] += float(r.line_taxable or 0)
        b["cgst"] += float(r.cgst_amount or 0)
        b["sgst"] += float(r.sgst_amount or 0)
        b["igst"] += float(r.igst_amount or 0)
        b["total_tax"] += float(r.cgst_amount or 0) + float(r.sgst_amount or 0) + float(r.igst_amount or 0)

    return {
        "date_from": start.date().isoformat(),
        "date_to": end.date().isoformat(),
        "hsn": list(by_hsn.values()),
    }


@router.get("/pos/reports/shift/{session_id}")
def report_shift(session_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    sess = db.query(POSSession).filter(POSSession.id == session_id, POSSession.business_id == business_id).first()
    if not sess:
        raise HTTPException(404, "Session not found")
    orders = db.query(POSOrder).filter(
        POSOrder.business_id == business_id, POSOrder.session_id == session_id,
        POSOrder.status.in_(["PAID", "REFUNDED"]),
    ).order_by(POSOrder.id.asc()).all()

    import json
    tender_totals = {}
    for o in orders:
        try:
            for t in json.loads(o.tenders_json or "[]"):
                m = (t.get("method") or "CASH").upper()
                tender_totals[m] = tender_totals.get(m, 0) + float(t.get("amount") or 0)
        except Exception:
            pass

    sales_total = float(sum(float(o.grand_total or 0) for o in orders))
    cgst = float(sum(float(o.cgst_total or 0) for o in orders))
    sgst = float(sum(float(o.sgst_total or 0) for o in orders))
    igst = float(sum(float(o.igst_total or 0) for o in orders))
    opening = float(sess.opening_cash or 0)
    cash_in = tender_totals.get("CASH", 0.0)
    # PO4.5 — petty cash expenses paid out of the till reduce expected cash
    from ...models.pos import POSPettyExpense
    _pe_rows = db.query(POSPettyExpense).filter(
        POSPettyExpense.business_id == business_id,
        POSPettyExpense.session_id == session_id,
    ).all()
    petty_cash_out = round(sum(float(r.amount or 0) for r in _pe_rows if (r.payment_method or "CASH").upper() == "CASH"), 2)
    expected_cash = opening + cash_in - petty_cash_out
    closing = float(sess.closing_cash) if sess.closing_cash is not None else None
    # PO4.7 — X/Z report type + denomination breakdown + difference reason
    from ...models.pos import POSCashDenomination
    _den_rows = db.query(POSCashDenomination).filter(POSCashDenomination.session_id == session_id).order_by(POSCashDenomination.denomination.desc()).all()
    denoms = [{"denomination": r.denomination, "qty": r.qty, "amount": float(r.amount or 0)} for r in _den_rows]
    report_type = "Z" if (sess.status or "").upper() == "CLOSED" else "X"

    return {
        "report_type": report_type,
        "session_id": sess.id, "store_id": sess.store_id, "status": sess.status,
        "opened_at": sess.opened_at.isoformat() if sess.opened_at else None,
        "closed_at": sess.closed_at.isoformat() if sess.closed_at else None,
        "opening_cash": opening,
        "cash_in": cash_in,
        "petty_cash_out": petty_cash_out,
        "expected_cash": expected_cash,
        "closing_cash": closing,
        "cash_difference": (closing - expected_cash) if closing is not None else None,
        "order_count": len(orders),
        "sales_total": sales_total,
        "cgst_total": cgst, "sgst_total": sgst, "igst_total": igst,
        "tender_totals": tender_totals,
        "petty_expenses": [{
            "id": r.id, "category": r.category, "amount": float(r.amount or 0),
            "payment_method": r.payment_method, "paid_to": r.paid_to,
            "reference": r.reference,
            "expense_date": r.expense_date.isoformat() if r.expense_date else None,
        } for r in _pe_rows],
        "denominations": denoms,
        "cash_difference_reason": sess.cash_difference_reason,
        "orders": [{
            "id": o.id, "invoice_number": o.invoice_number, "status": o.status,
            "grand_total": float(o.grand_total or 0),
            "created_at": o.created_at.isoformat() if o.created_at else None,
        } for o in orders],
    }


@router.get("/pos/reports/xz/{session_id}")
def report_xz(session_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """X (mid-shift, OPEN) / Z (end-of-shift, CLOSED) report — same payload as shift report, report_type surfaced."""
    return report_shift(session_id=session_id, db=db, business_id=business_id)
