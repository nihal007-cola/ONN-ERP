"""Shipping-ready POS extras: promotions, gift vouchers, omnichannel (stock-elsewhere, BOPIS)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import FGUnit, MasterFG, Store, User, POSOrder
from ...models.pos import POSPromotion, POSGiftVoucher, POSGiftVoucherRedemption, POSBopisReservation
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["POS Extras"])


# ============== PROMOTIONS ==============
class PromoIn(BaseModel):
    name: str
    rule_type: str = "PERCENT"   # PERCENT | FLAT | CATEGORY_PCT | COUPON | BOGO | BUY_X_GET_Y | SLAB
    value: float = 0
    category_or_sku: Optional[str] = None
    coupon_code: Optional[str] = None
    min_bill: float = 0
    active_from: Optional[str] = None
    active_to: Optional[str] = None
    is_active: bool = True
    # PO4.1/PO4.2 extended fields
    buy_qty: Optional[int] = None
    get_qty: Optional[int] = None
    get_discount_pct: float = 100
    get_item_scope: Optional[str] = None
    slab_json: Optional[str] = None
    store_id: Optional[str] = None
    customer_segment: Optional[str] = None
    priority: int = 100
    stackable: bool = True
    auto_apply: bool = False
    max_discount_amount: Optional[float] = None
    usage_limit_total: Optional[int] = None
    usage_limit_per_customer: Optional[int] = None


@router.get("/pos/promotions")
def list_promotions(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(POSPromotion).filter(POSPromotion.business_id == business_id).order_by(POSPromotion.id.desc()).all()
    return [{
        "id": p.id, "name": p.name, "rule_type": p.rule_type, "value": float(p.value or 0),
        "category_or_sku": p.category_or_sku, "coupon_code": p.coupon_code,
        "min_bill": float(p.min_bill or 0), "is_active": p.is_active,
        "active_from": p.active_from.isoformat() if p.active_from else None,
        "active_to": p.active_to.isoformat() if p.active_to else None,
        "buy_qty": p.buy_qty, "get_qty": p.get_qty,
        "get_discount_pct": float(p.get_discount_pct if p.get_discount_pct is not None else 100),
        "get_item_scope": p.get_item_scope, "slab_json": p.slab_json,
        "store_id": p.store_id, "customer_segment": p.customer_segment,
        "priority": p.priority, "stackable": p.stackable, "auto_apply": p.auto_apply,
        "max_discount_amount": float(p.max_discount_amount) if p.max_discount_amount is not None else None,
        "usage_limit_total": p.usage_limit_total, "usage_limit_per_customer": p.usage_limit_per_customer,
        "used_count": p.used_count or 0,
    } for p in rows]


@router.post("/pos/promotions")
def create_promotion(body: PromoIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    p = POSPromotion(
        business_id=business_id, name=body.name, rule_type=body.rule_type,
        value=body.value, category_or_sku=body.category_or_sku, coupon_code=body.coupon_code,
        min_bill=body.min_bill, is_active=body.is_active,
        active_from=datetime.fromisoformat(body.active_from) if body.active_from else None,
        active_to=datetime.fromisoformat(body.active_to) if body.active_to else None,
        buy_qty=body.buy_qty, get_qty=body.get_qty, get_discount_pct=body.get_discount_pct,
        get_item_scope=body.get_item_scope, slab_json=body.slab_json,
        store_id=body.store_id, customer_segment=body.customer_segment,
        priority=body.priority, stackable=body.stackable, auto_apply=body.auto_apply,
        max_discount_amount=body.max_discount_amount,
        usage_limit_total=body.usage_limit_total,
        usage_limit_per_customer=body.usage_limit_per_customer,
        used_count=0,
    )
    db.add(p); db.commit(); db.refresh(p)
    return {"success": True, "id": p.id, "name": p.name}


@router.delete("/pos/promotions/{promo_id}")
def delete_promotion(promo_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    p = db.query(POSPromotion).filter(POSPromotion.id == promo_id, POSPromotion.business_id == business_id).first()
    if not p:
        raise HTTPException(404, "Promotion not found")
    db.delete(p); db.commit()
    return {"success": True}


def find_active_promo(db: Session, business_id: str, coupon_code: str | None) -> POSPromotion | None:
    now = datetime.now()
    q = db.query(POSPromotion).filter(POSPromotion.business_id == business_id, POSPromotion.is_active == True)
    if coupon_code:
        q = q.filter(POSPromotion.coupon_code == coupon_code)
    else:
        q = q.filter(POSPromotion.coupon_code == None)
    proms = q.all()
    for p in proms:
        if p.active_from and p.active_from > now:
            continue
        if p.active_to and p.active_to < now:
            continue
        return p
    return None


# ============== GIFT VOUCHERS ==============
class VoucherIn(BaseModel):
    code: Optional[str] = None
    amount: float
    expires_in_days: Optional[int] = None
    # PO4.6 — third-party e-GV fields
    issuer_type: str = "IN_HOUSE"   # IN_HOUSE | THIRD_PARTY
    issuer_name: Optional[str] = None
    recipient_name: Optional[str] = None
    recipient_phone: Optional[str] = None
    is_e_gv: bool = False
    approval_ref: Optional[str] = None
    notes: Optional[str] = None


def _voucher_dict(v: POSGiftVoucher) -> dict:
    return {
        "id": v.id, "code": v.code, "initial_amount": float(v.initial_amount or 0),
        "balance_amount": float(v.balance_amount or 0), "status": v.status,
        "issued_at": v.issued_at.isoformat() if v.issued_at else None,
        "expires_at": v.expires_at.isoformat() if v.expires_at else None,
        "issuer_type": v.issuer_type or "IN_HOUSE", "issuer_name": v.issuer_name,
        "recipient_name": v.recipient_name, "recipient_phone": v.recipient_phone,
        "is_e_gv": bool(v.is_e_gv), "approval_ref": v.approval_ref,
        "notes": v.notes,
    }


def _expire_if_due(v: POSGiftVoucher) -> bool:
    """Flip an ACTIVE voucher to EXPIRED if its expires_at has passed. Returns True if expired."""
    if v.status == "ACTIVE" and v.expires_at and v.expires_at < datetime.now():
        v.status = "EXPIRED"
        return True
    return False


@router.get("/pos/gift-vouchers")
def list_vouchers(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(POSGiftVoucher).filter(POSGiftVoucher.business_id == business_id).order_by(POSGiftVoucher.id.desc()).limit(200).all()
    changed = False
    for v in rows:
        if _expire_if_due(v):
            changed = True
    if changed:
        db.commit()
    return [_voucher_dict(v) for v in rows]


@router.post("/pos/gift-vouchers")
def issue_voucher(body: VoucherIn, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    import secrets
    if body.amount <= 0:
        raise HTTPException(400, "amount must be > 0")
    issuer_type = (body.issuer_type or "IN_HOUSE").upper()
    if issuer_type not in ("IN_HOUSE", "THIRD_PARTY"):
        raise HTTPException(400, "issuer_type must be IN_HOUSE or THIRD_PARTY")
    if issuer_type == "THIRD_PARTY" and not body.approval_ref:
        raise HTTPException(400, "approval_ref required for THIRD_PARTY vouchers")
    code = (body.code or ("GV-" + secrets.token_hex(4).upper())).strip()
    if db.query(POSGiftVoucher).filter(POSGiftVoucher.code == code).first():
        raise HTTPException(400, "Voucher code exists")
    v = POSGiftVoucher(
        business_id=business_id, code=code, initial_amount=body.amount,
        balance_amount=body.amount, status="ACTIVE",
        expires_at=(datetime.now() + timedelta(days=body.expires_in_days)) if body.expires_in_days is not None else None,
        issuer_type=issuer_type, issuer_name=body.issuer_name,
        recipient_name=body.recipient_name, recipient_phone=body.recipient_phone,
        is_e_gv=body.is_e_gv, approval_ref=body.approval_ref, notes=body.notes,
        created_by=user.id,
    )
    db.add(v); db.commit(); db.refresh(v)
    return {"success": True, "code": v.code, "balance": float(v.balance_amount), "voucher": _voucher_dict(v)}


@router.get("/pos/gift-vouchers/{code}")
def voucher_balance(code: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    v = db.query(POSGiftVoucher).filter(POSGiftVoucher.code == code, POSGiftVoucher.business_id == business_id).first()
    if not v:
        raise HTTPException(404, "Voucher not found")
    if _expire_if_due(v):
        db.commit()
    return {"code": v.code, "status": v.status, "balance_amount": float(v.balance_amount or 0)}


@router.get("/pos/gift-vouchers/{code}/redemptions")
def voucher_redemptions(code: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    v = db.query(POSGiftVoucher).filter(POSGiftVoucher.code == code, POSGiftVoucher.business_id == business_id).first()
    if not v:
        raise HTTPException(404, "Voucher not found")
    rows = db.query(POSGiftVoucherRedemption).filter(POSGiftVoucherRedemption.voucher_id == v.id).order_by(POSGiftVoucherRedemption.id.asc()).all()
    return [{
        "id": r.id, "amount": float(r.amount or 0), "order_id": r.order_id,
        "store_id": r.store_id, "redeemed_by": r.redeemed_by,
        "redeemed_at": r.redeemed_at.isoformat() if r.redeemed_at else None,
    } for r in rows]


@router.post("/pos/gift-vouchers/{code}/void")
def void_voucher(code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    role = (getattr(user, "role", None) or "").lower()
    if role not in ("admin", "manager", "store_manager"):
        raise HTTPException(403, "Only a manager or admin can void a voucher")
    v = db.query(POSGiftVoucher).filter(POSGiftVoucher.code == code, POSGiftVoucher.business_id == business_id).first()
    if not v:
        raise HTTPException(404, "Voucher not found")
    if v.status in ("REDEEMED", "VOID"):
        raise HTTPException(400, f"Voucher {code} is {v.status}")
    v.status = "VOID"
    v.balance_amount = 0
    db.commit()
    return {"success": True, "code": v.code, "status": v.status}


def redeem_voucher(db: Session, business_id: str, code: str, amount: float, order_id: int | None = None, store_id: str | None = None, redeemed_by: int | None = None):
    v = db.query(POSGiftVoucher).filter(POSGiftVoucher.code == code, POSGiftVoucher.business_id == business_id).first()
    if not v:
        raise HTTPException(404, "Gift voucher not found")
    if _expire_if_due(v):
        db.commit()
        raise HTTPException(400, f"Voucher {code} is EXPIRED")
    if v.status != "ACTIVE":
        raise HTTPException(400, f"Voucher {code} is {v.status}")
    if float(v.balance_amount or 0) + 1e-6 < amount:
        raise HTTPException(400, f"Voucher balance {v.balance_amount} < {amount}")
    v.balance_amount = float(v.balance_amount) - amount
    if v.balance_amount <= 0:
        v.balance_amount = 0
        v.status = "REDEEMED"
    v.redeemed_order_id = order_id
    # PO4.6 — redemption ledger row
    db.add(POSGiftVoucherRedemption(
        voucher_id=v.id, order_id=order_id, amount=amount,
        store_id=store_id, redeemed_by=redeemed_by,
    ))
    return v


# ============== OMNICHANNEL ==============
@router.get("/pos/stock-elsewhere/{code}")
def stock_elsewhere(code: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Given barcode_id or scan_token, find unit and list all stores holding the same SKU."""
    u = db.query(FGUnit).filter(FGUnit.business_id == business_id,
                                (FGUnit.barcode_id == code) | (FGUnit.scan_token == code)).first()
    if not u:
        raise HTTPException(404, "Unit not found")
    fg = db.query(MasterFG).filter(MasterFG.id == int(u.master_fg_id)).first() if u.master_fg_id else None
    fg_code = fg.fg_code if fg else None

    same_units = []
    if fg_code:
        ids = [str(x.id) for x in db.query(MasterFG).filter(MasterFG.fg_code == fg_code).all()]
        same_units = db.query(FGUnit).filter(FGUnit.business_id == business_id,
                                             FGUnit.master_fg_id.in_(ids),
                                             FGUnit.status == "IN_STOCK").all()

    store_ids = {x.store_id for x in same_units if x.store_id}
    store_map = {}
    if store_ids:
        for st in db.query(Store).filter(Store.id.in_(list(store_ids))).all():
            store_map[st.id] = {"id": st.id, "name": st.name, "type": st.type}

    by_store = {}
    for x in same_units:
        key = x.store_id or "GODOWN"
        by_store.setdefault(key, {"store_id": x.store_id, "store_name": (store_map.get(x.store_id, {}).get("name") if x.store_id else "Master Godown"), "count": 0, "barcodes": []})
        by_store[key]["count"] += 1
        by_store[key]["barcodes"].append(x.barcode_id)

    return {
        "barcode_id": u.barcode_id, "fg_code": fg_code or "", "design_name": fg.design_name if fg else "",
        "color": fg.color if fg else "", "size": getattr(fg, "size", None) if fg else "FREE",
        "current_store_id": u.store_id, "status": u.status,
        "available_at": list(by_store.values()),
    }


class BopisReserveIn(BaseModel):
    barcode: str
    store_id: str
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    expires_in_hours: int = 24


@router.post("/pos/bopis/reserve")
def bopis_reserve(body: BopisReserveIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    u = db.query(FGUnit).filter(FGUnit.barcode_id == body.barcode, FGUnit.business_id == business_id, FGUnit.status == "IN_STOCK").first()
    if not u:
        raise HTTPException(400, "Unit not available in stock")
    r = POSBopisReservation(
        business_id=business_id, store_id=body.store_id, barcode=body.barcode,
        status="RESERVED", customer_name=body.customer_name, customer_phone=body.customer_phone,
        expires_at=datetime.now() + timedelta(hours=body.expires_in_hours),
    )
    db.add(r); db.commit(); db.refresh(r)
    return {"success": True, "reservation_id": r.id, "status": r.status}


@router.get("/pos/bopis")
def bopis_list(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(POSBopisReservation).filter(POSBopisReservation.business_id == business_id).order_by(POSBopisReservation.id.desc()).limit(200).all()
    return [{
        "id": r.id, "store_id": r.store_id, "barcode": r.barcode, "status": r.status,
        "customer_name": r.customer_name, "customer_phone": r.customer_phone,
        "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.post("/pos/bopis/{res_id}/fulfill")
def bopis_fulfill(res_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(POSBopisReservation).filter(POSBopisReservation.id == res_id, POSBopisReservation.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Reservation not found")
    if r.status != "RESERVED":
        raise HTTPException(400, f"Reservation is {r.status}")
    r.status = "FULFILLED"
    db.commit()
    return {"success": True, "reservation_id": r.id, "status": r.status}


@router.post("/pos/bopis/{res_id}/cancel")
def bopis_cancel(res_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(POSBopisReservation).filter(POSBopisReservation.id == res_id, POSBopisReservation.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Reservation not found")
    r.status = "CANCELLED"
    db.commit()
    return {"success": True, "reservation_id": r.id, "status": r.status}
