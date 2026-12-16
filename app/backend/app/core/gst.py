"""Indian GST pricing & breakdown engine for ONNerp POS.

Pure functions + one ERPNext price lookup helper.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

DEFAULT_HSN = "61091000"
DEFAULT_STATE = "West Bengal"


def _d(v) -> Decimal:
    try:
        return Decimal(str(v or 0))
    except Exception:
        return Decimal("0")


def _q2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def apparel_tax_rate(unit_price) -> Decimal:
    """Apparel GST slab: > Rs 1000 => 12%, else 5%."""
    p = _d(unit_price)
    return Decimal("12") if p > Decimal("1000") else Decimal("5")


async def fetch_erpnext_item_price(fg_code: str, price_list: str = "Standard Selling") -> float:
    """Fetch selling price from ERPNext Item Price (INR). Returns 0.0 if not found."""
    if not fg_code:
        return 0.0
    try:
        from ..erpnext.client import erpnext_client
        rows = await erpnext_client.get_list(
            "Item Price",
            filters={"item_code": fg_code, "price_list": price_list},
            fields=["price_list_rate", "currency"],
            limit=1,
        )
        if rows:
            return float(rows[0].get("price_list_rate") or 0)
    except Exception as e:
        print("ERPNext Item Price lookup failed:", e)
    return 0.0


def fetch_erpnext_item_price_sync(fg_code: str, price_list: str = "Standard Selling") -> float:
    """Sync wrapper using asyncio.run (call from sync FastAPI endpoint)."""
    import asyncio
    try:
        return asyncio.run(fetch_erpnext_item_price(fg_code, price_list))
    except Exception as e:
        print("ERPNext Item Price sync lookup failed:", e)
        return 0.0


async def fetch_erpnext_hsn(fg_code: str) -> str:
    if not fg_code:
        return DEFAULT_HSN
    try:
        from ..erpnext.client import erpnext_client
        doc = await erpnext_client.get_doc("Item", fg_code)
        hsn = (doc or {}).get("gst_hsn_code") or ""
        return hsn or DEFAULT_HSN
    except Exception:
        return DEFAULT_HSN


def compute_bill_breakdown(
    lines: list[dict[str, Any]],
    *,
    store_state: str = DEFAULT_STATE,
    customer_state: str | None = None,
    customer_gstin: str | None = None,
    bill_discount: float = 0,
    bill_discount_type: str = "AMOUNT",  # AMOUNT | PERCENT
) -> dict[str, Any]:
    """Compute full GST breakdown for a POS bill.

    Each input line dict expects:
      barcode_id, fg_code, design_name, color, size, unit_price,
      qty (default 1), hsn_code (optional), discount_pct (optional),
      discount_amount (optional)
    """
    store_st = (store_state or DEFAULT_STATE).strip().lower()
    cust_st = (customer_state or "").strip().lower()
    # Inter-state only if customer has a state/gstin different from store
    is_interstate = bool(cust_st and cust_st != store_st)
    if customer_gstin and not cust_st:
        # Without explicit state, assume intra-state for WB GSTIN prefix 19
        is_interstate = False

    out_lines: list[dict[str, Any]] = []
    subtotal_after_line_disc = Decimal("0")

    for ln in lines:
        qty = int(ln.get("qty") or 1)
        unit_price = _d(ln.get("unit_price"))
        gross = unit_price * qty

        disc_pct = _d(ln.get("discount_pct"))
        disc_amt = _d(ln.get("discount_amount"))
        if disc_pct and not disc_amt:
            disc_amt = gross * disc_pct / Decimal("100")
        disc_amt = min(disc_amt, gross)
        line_taxable = gross - disc_amt
        subtotal_after_line_disc += line_taxable

        out_lines.append({
            "barcode_id": ln.get("barcode_id"),
            "fg_code": ln.get("fg_code") or "",
            "design_name": ln.get("design_name") or "",
            "color": ln.get("color") or "",
            "size": ln.get("size") or "FREE",
            "qty": qty,
            "unit_price": float(_q2(unit_price)),
            "gross": float(_q2(gross)),
            "discount_pct": float(_q2(disc_pct)),
            "discount_amount": float(_q2(disc_amt)),
            "line_taxable": float(_q2(line_taxable)),
            "hsn_code": ln.get("hsn_code") or DEFAULT_HSN,
            "tax_rate": float(apparel_tax_rate(unit_price)),
            "_taxable_dec": line_taxable,
        })

    # Bill-level discount spread proportionally across lines
    bill_disc = _d(bill_discount)
    if bill_disc and subtotal_after_line_disc > 0:
        if (bill_discount_type or "AMOUNT").upper() == "PERCENT":
            bill_disc = subtotal_after_line_disc * bill_disc / Decimal("100")
        bill_disc = min(bill_disc, subtotal_after_line_disc)
        for ln in out_lines:
            share = (ln["_taxable_dec"] / subtotal_after_line_disc) * bill_disc
            ln["_taxable_dec"] = ln["_taxable_dec"] - share
            ln["discount_amount"] = float(_q2(_d(ln["discount_amount"]) + share))
            ln["line_taxable"] = float(_q2(ln["_taxable_dec"]))
    else:
        bill_disc = Decimal("0")

    total_discount = Decimal("0")
    taxable_total = Decimal("0")
    cgst_total = Decimal("0")
    sgst_total = Decimal("0")
    igst_total = Decimal("0")

    for ln in out_lines:
        taxable = ln["_taxable_dec"]
        rate = _d(ln["tax_rate"])
        if is_interstate:
            igst = taxable * rate / Decimal("100")
            cgst = Decimal("0")
            sgst = Decimal("0")
        else:
            cgst = taxable * (rate / Decimal("2")) / Decimal("100")
            sgst = taxable * (rate / Decimal("2")) / Decimal("100")
            igst = Decimal("0")

        ln["cgst_amount"] = float(_q2(cgst))
        ln["sgst_amount"] = float(_q2(sgst))
        ln["igst_amount"] = float(_q2(igst))
        ln["line_total"] = float(_q2(taxable + cgst + sgst + igst))
        ln["tax_amount"] = float(_q2(cgst + sgst + igst))

        total_discount += _d(ln["discount_amount"])
        taxable_total += taxable
        cgst_total += cgst
        sgst_total += sgst
        igst_total += igst
        ln.pop("_taxable_dec", None)

    pre_round = taxable_total + cgst_total + sgst_total + igst_total
    grand = _q2(pre_round).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    round_off = grand - _q2(pre_round)

    return {
        "lines": out_lines,
        "is_interstate": is_interstate,
        "store_state": store_state or DEFAULT_STATE,
        "customer_state": customer_state or store_state or DEFAULT_STATE,
        "taxable_value": float(_q2(taxable_total)),
        "discount_total": float(_q2(total_discount)),
        "cgst_total": float(_q2(cgst_total)),
        "sgst_total": float(_q2(sgst_total)),
        "igst_total": float(_q2(igst_total)),
        "round_off": float(_q2(round_off)),
        "grand_total": float(grand),
        "total_tax": float(_q2(cgst_total + sgst_total + igst_total)),
    }
