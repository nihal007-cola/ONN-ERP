"""Ginesys-parity promotions engine evaluator (PO4.2).

Pure evaluation — no DB writes. Callers (pos quote/sale) pass the cart lines
and get back structured discounts to feed into compute_bill_breakdown.

Supported rule_type:
  PERCENT       - value% off all lines
  COUPON        - value% off all lines (coupon-triggered)
  CATEGORY_PCT  - value% off lines whose fg_code contains category_or_sku
  FLAT          - value (Rs) off the bill
  BOGO          - buy_qty + get_qty; get_qty units at get_discount_pct% off
  BUY_X_GET_Y   - same as BOGO with get_item_scope SAME|CATEGORY|ANY
  SLAB          - slab_json: [{min_qty,max_qty,discount_pct}] or
                           [{min_amount,discount_pct}]
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models.pos import POSPromotion


def _active(p: POSPromotion, now: datetime) -> bool:
    if not p.is_active:
        return False
    if p.active_from and p.active_from > now:
        return False
    if p.active_to and p.active_to < now:
        return False
    return True


def _matches_store(p: POSPromotion, store_id: Optional[str]) -> bool:
    if not p.store_id:
        return True
    return p.store_id == store_id


def _matches_segment(p: POSPromotion, segment: Optional[str]) -> bool:
    if not p.customer_segment:
        return True
    return p.customer_segment == (segment or "WALK_IN")


def _line_matches_category(line: dict, cat: Optional[str]) -> bool:
    if not cat:
        return True
    fg = (line.get("fg_code") or "").upper()
    return cat.upper() in fg


def _parse_slabs(raw: Optional[str]) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _apply_pct_to_lines(lines: list[dict], pct: float, *, match_cat: Optional[str] = None):
    """Return (line_discounts dict barcode->pct, total_discount_amt)."""
    out: dict[str, float] = {}
    total = 0.0
    for l in lines:
        if match_cat is not None and not _line_matches_category(l, match_cat):
            continue
        price = float(l.get("unit_price") or 0)
        qty = int(l.get("qty") or 1)
        amt = round(price * qty * pct / 100.0, 2)
        if amt <= 0:
            continue
        bc = l.get("barcode_id") or l.get("barcode")
        out[bc] = out.get(bc, 0.0) + pct
        total += amt
    return out, round(total, 2)


def _eval_bogo(lines: list[dict], p: POSPromotion) -> tuple[dict, dict, float]:
    """Return (line_pct_add, line_amt_add, total_discount)."""
    buy = int(p.buy_qty or 0)
    get = int(p.get_qty or 0)
    disc_pct = float(p.get_discount_pct if p.get_discount_pct is not None else 100)
    scope = (p.get_item_scope or "SAME").upper()
    if buy <= 0 or get <= 0:
        return {}, {}, 0.0
    group = buy + get

    line_pct: dict[str, float] = {}
    line_amt: dict[str, float] = {}
    total = 0.0

    # Group eligible lines by scope
    buckets: dict[str, list[dict]] = {}
    for l in lines:
        if scope == "CATEGORY" and p.category_or_sku:
            if not _line_matches_category(l, p.category_or_sku):
                continue
        key = (l.get("fg_code") or "ANY") if scope == "SAME" else "ANY"
        buckets.setdefault(key, []).append(l)

    for _key, ls in buckets.items():
        # total qty across bucket; units are fungible within a bucket
        total_qty = sum(int(x.get("qty") or 1) for x in ls)
        if total_qty < group:
            continue
        groups = total_qty // group
        free_units = groups * get
        # discount free_units worth of price, spread over the bucket's cheapest? use each line's own price
        remaining_free = free_units
        # iterate lines; take free units from each line (proportional simplistic: from first line upward)
        for x in ls:
            if remaining_free <= 0:
                break
            q = int(x.get("qty") or 1)
            take = min(q, remaining_free)
            remaining_free -= take
            price = float(x.get("unit_price") or 0)
            amt = round(price * take * disc_pct / 100.0, 2)
            if amt <= 0:
                continue
            bc = x.get("barcode_id") or x.get("barcode")
            line_amt[bc] = line_amt.get(bc, 0.0) + amt
            total += amt
    return line_pct, line_amt, round(total, 2)


def _eval_slab(lines: list[dict], p: POSPromotion, subtotal: float) -> tuple[dict, float, float]:
    slabs = _parse_slabs(p.slab_json)
    if not slabs:
        return {}, 0.0, 0.0
    total_qty = sum(int(l.get("qty") or 1) for l in lines)
    best_pct = 0.0
    for s in slabs:
        try:
            if "min_qty" in s:
                mn = float(s.get("min_qty") or 0)
                mx = s.get("max_qty")
                if total_qty >= mn and (mx is None or total_qty <= float(mx)):
                    best_pct = max(best_pct, float(s.get("discount_pct") or 0))
            elif "min_amount" in s:
                mn = float(s.get("min_amount") or 0)
                mx = s.get("max_amount")
                if subtotal >= mn and (mx is None or subtotal <= float(mx)):
                    best_pct = max(best_pct, float(s.get("discount_pct") or 0))
        except Exception:
            continue
    if best_pct <= 0:
        return {}, 0.0, 0.0
    line_pct, total = _apply_pct_to_lines(lines, best_pct)
    return line_pct, best_pct, total


def evaluate_promotions(
    db: Session,
    business_id: str,
    lines: list[dict],
    *,
    store_id: Optional[str] = None,
    customer_segment: Optional[str] = None,
    coupon_code: Optional[str] = None,
    subtotal: Optional[float] = None,
) -> dict[str, Any]:
    """Evaluate all applicable promotions for a cart.

    Returns:
      {
        applied: [ {id,name,rule_type,value,discount_amount}, ... ],
        line_pct: {barcode: extra_pct},
        line_amt: {barcode: extra_amount},
        bill_discount: float,
        bill_discount_type: "AMOUNT",
        warnings: [str],
      }
    """
    now = datetime.now()
    if subtotal is None:
        subtotal = sum((float(l.get("unit_price") or 0) * int(l.get("qty") or 1)) for l in lines)

    q = db.query(POSPromotion).filter(
        POSPromotion.business_id == business_id,
        POSPromotion.is_active == True,  # noqa: E712
    )
    candidates = [p for p in q.all() if _active(p, now)]

    # coupon-triggered vs auto-apply
    selected: list[POSPromotion] = []
    for p in candidates:
        if p.coupon_code:
            if coupon_code and p.coupon_code == coupon_code:
                selected.append(p)
        else:
            if p.auto_apply:
                selected.append(p)
    # scope filters
    selected = [p for p in selected if _matches_store(p, store_id)]
    selected = [p for p in selected if _matches_segment(p, customer_segment)]
    # usage limit total
    selected = [p for p in selected if not (p.usage_limit_total and (p.used_count or 0) >= p.usage_limit_total)]
    # min bill
    selected = [p for p in selected if subtotal >= float(p.min_bill or 0)]

    selected.sort(key=lambda p: (p.priority if p.priority is not None else 100, p.id))

    applied: list[dict] = []
    line_pct: dict[str, float] = {}
    line_amt: dict[str, float] = {}
    bill_discount = 0.0
    warnings: list[str] = []
    stopped = False

    for p in selected:
        if stopped:
            break
        rtype = (p.rule_type or "").upper()
        val = float(p.value or 0)
        this_discount = 0.0

        if rtype in ("PERCENT", "COUPON"):
            pct_map, total = _apply_pct_to_lines(lines, val)
            for bc, pct in pct_map.items():
                line_pct[bc] = line_pct.get(bc, 0.0) + pct
            this_discount = total

        elif rtype == "CATEGORY_PCT":
            pct_map, total = _apply_pct_to_lines(lines, val, match_cat=p.category_or_sku)
            for bc, pct in pct_map.items():
                line_pct[bc] = line_pct.get(bc, 0.0) + pct
            this_discount = total

        elif rtype == "FLAT":
            bill_discount += val
            this_discount = val

        elif rtype in ("BOGO", "BUY_X_GET_Y"):
            _lp, amt_map, total = _eval_bogo(lines, p)
            for bc, amt in amt_map.items():
                line_amt[bc] = line_amt.get(bc, 0.0) + amt
            this_discount = total

        elif rtype == "SLAB":
            pct_map, _best, total = _eval_slab(lines, p, subtotal)
            for bc, pct in pct_map.items():
                line_pct[bc] = line_pct.get(bc, 0.0) + pct
            this_discount = total

        # cap
        if p.max_discount_amount and this_discount > float(p.max_discount_amount):
            this_discount = float(p.max_discount_amount)
            warnings.append(f"Promo {p.name} capped at {this_discount}")

        if this_discount > 0:
            applied.append({
                "id": p.id, "name": p.name, "rule_type": rtype,
                "value": val, "discount_amount": round(this_discount, 2),
            })

        if not p.stackable:
            stopped = True

    return {
        "applied": applied,
        "line_pct": line_pct,
        "line_amt": line_amt,
        "bill_discount": round(bill_discount, 2),
        "bill_discount_type": "AMOUNT",
        "warnings": warnings,
    }
