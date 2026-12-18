"""Ginesys Price List model — Phase 1 pricing API.

Price lists (RSP/WSP/MRP/STANDARD/EFFECTIVE/FIFO), price list items per
design+colour (master_fg_id), party assignment (master_data.price_list_id),
store price overrides, and rate resolution (store override -> price list).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models.master import PriceList, PriceListItem, StorePriceOverride, MasterFG
from ...security.auth import current_business_id

router = APIRouter(prefix="/api", tags=["Pricing"])


# ---------- schemas ----------
class PriceListIn(BaseModel):
    name: str
    price_type: str = "RSP"
    factor_pct: Optional[float] = None
    include_tax: bool = False
    round_off: str = "ROUND"
    is_active: bool = True


class PriceListItemIn(BaseModel):
    master_fg_id: int
    rate: float
    fixed_price: bool = False
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None


class SetRateIn(BaseModel):
    master_fg_id: int
    price_type: str = "RSP"   # RSP | WSP | ...
    rate: float
    store_id: Optional[str] = None  # if given -> store override


# ---------- price lists CRUD ----------
@router.get("/pricing/price-lists")
def list_price_lists(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(PriceList).filter(PriceList.business_id == business_id).order_by(PriceList.id.asc()).all()
    return [{
        "id": p.id, "name": p.name, "price_type": p.price_type,
        "factor_pct": float(p.factor_pct) if p.factor_pct is not None else None,
        "include_tax": p.include_tax, "round_off": p.round_off, "is_active": p.is_active,
    } for p in rows]


@router.post("/pricing/price-lists")
def create_price_list(body: PriceListIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    if db.query(PriceList).filter(PriceList.business_id == business_id, PriceList.name == body.name).first():
        raise HTTPException(400, "Price list name exists")
    p = PriceList(
        business_id=business_id, name=body.name, price_type=body.price_type.upper(),
        factor_pct=body.factor_pct, include_tax=body.include_tax, round_off=body.round_off, is_active=body.is_active,
    )
    db.add(p); db.commit(); db.refresh(p)
    return {"success": True, "id": p.id, "name": p.name, "price_type": p.price_type}


@router.put("/pricing/price-lists/{list_id}")
def update_price_list(list_id: int, body: PriceListIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    p = db.query(PriceList).filter(PriceList.id == list_id, PriceList.business_id == business_id).first()
    if not p:
        raise HTTPException(404, "Price list not found")
    p.name = body.name
    p.price_type = body.price_type.upper()
    p.factor_pct = body.factor_pct
    p.include_tax = body.include_tax
    p.round_off = body.round_off
    p.is_active = body.is_active
    db.commit()
    return {"success": True, "id": p.id}


# ---------- price list items ----------
@router.get("/pricing/price-lists/{list_id}/items")
def list_price_list_items(list_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    pl = db.query(PriceList).filter(PriceList.id == list_id, PriceList.business_id == business_id).first()
    if not pl:
        raise HTTPException(404, "Price list not found")
    items = db.query(PriceListItem).filter(PriceListItem.price_list_id == list_id).all()
    fg_ids = [i.master_fg_id for i in items]
    fgs = {}
    if fg_ids:
        for fg in db.query(MasterFG).filter(MasterFG.id.in_(fg_ids)).all():
            fgs[fg.id] = fg
    return [{
        "id": i.id, "master_fg_id": i.master_fg_id,
        "fg_code": fgs.get(i.master_fg_id).fg_code if fgs.get(i.master_fg_id) else "",
        "design_name": fgs.get(i.master_fg_id).design_name if fgs.get(i.master_fg_id) else "",
        "color": fgs.get(i.master_fg_id).color if fgs.get(i.master_fg_id) else "",
        "rate": float(i.rate), "fixed_price": i.fixed_price,
        "effective_from": i.effective_from.isoformat() if i.effective_from else None,
        "effective_to": i.effective_to.isoformat() if i.effective_to else None,
    } for i in items]


@router.post("/pricing/price-lists/{list_id}/items")
def upsert_price_list_item(list_id: int, body: PriceListItemIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    pl = db.query(PriceList).filter(PriceList.id == list_id, PriceList.business_id == business_id).first()
    if not pl:
        raise HTTPException(404, "Price list not found")
    fg = db.query(MasterFG).filter(MasterFG.id == body.master_fg_id, MasterFG.business_id == business_id).first()
    if not fg:
        raise HTTPException(404, "MasterFG not found")
    item = db.query(PriceListItem).filter(PriceListItem.price_list_id == list_id, PriceListItem.master_fg_id == body.master_fg_id).first()
    if item:
        item.rate = body.rate
        item.fixed_price = body.fixed_price
    else:
        item = PriceListItem(
            business_id=business_id, price_list_id=list_id, master_fg_id=body.master_fg_id,
            rate=body.rate, fixed_price=body.fixed_price,
            effective_from=datetime.fromisoformat(body.effective_from) if body.effective_from else None,
            effective_to=datetime.fromisoformat(body.effective_to) if body.effective_to else None,
        )
        db.add(item)
    db.commit()
    return {"success": True, "master_fg_id": body.master_fg_id, "rate": float(body.rate)}


@router.delete("/pricing/price-lists/{list_id}/items/{master_fg_id}")
def delete_price_list_item(list_id: int, master_fg_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    item = db.query(PriceListItem).filter(PriceListItem.price_list_id == list_id, PriceListItem.master_fg_id == master_fg_id).first()
    if not item:
        raise HTTPException(404, "Item not found")
    db.delete(item); db.commit()
    return {"success": True}


# ---------- convenience: set rate by price_type (+ optional store override) ----------
@router.post("/pricing/set-rate")
def set_rate(body: SetRateIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    fg = db.query(MasterFG).filter(MasterFG.id == body.master_fg_id, MasterFG.business_id == business_id).first()
    if not fg:
        raise HTTPException(404, "MasterFG not found")
    if body.store_id:
        spo = db.query(StorePriceOverride).filter(
            StorePriceOverride.store_id == body.store_id, StorePriceOverride.master_fg_id == body.master_fg_id).first()
        if spo:
            spo.rate = body.rate
        else:
            db.add(StorePriceOverride(business_id=business_id, store_id=body.store_id,
                                      master_fg_id=body.master_fg_id, rate=body.rate))
        db.commit()
        return {"success": True, "store_id": body.store_id, "master_fg_id": body.master_fg_id, "rate": float(body.rate)}
    pl = db.query(PriceList).filter(PriceList.business_id == business_id,
                                    PriceList.price_type == body.price_type.upper(),
                                    PriceList.is_active == True).first()
    if not pl:
        raise HTTPException(404, f"Price list for type {body.price_type} not found")
    item = db.query(PriceListItem).filter(PriceListItem.price_list_id == pl.id, PriceListItem.master_fg_id == body.master_fg_id).first()
    if item:
        item.rate = body.rate
    else:
        db.add(PriceListItem(business_id=business_id, price_list_id=pl.id, master_fg_id=body.master_fg_id, rate=body.rate))
    db.commit()
    return {"success": True, "price_list_id": pl.id, "price_type": pl.price_type,
            "master_fg_id": body.master_fg_id, "rate": float(body.rate)}


# ---------- resolve effective rate (store override -> price list) ----------
@router.get("/pricing/resolve")
def resolve_rate(master_fg_id: int, price_type: str = "RSP", store_id: Optional[str] = None,
                 db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    if store_id:
        spo = db.query(StorePriceOverride).filter(
            StorePriceOverride.store_id == store_id, StorePriceOverride.master_fg_id == master_fg_id).first()
        if spo and spo.rate is not None and float(spo.rate) > 0:
            return {"master_fg_id": master_fg_id, "rate": float(spo.rate), "source": "store_override", "price_type": price_type}
    pl = db.query(PriceList).filter(PriceList.business_id == business_id,
                                    PriceList.price_type == price_type.upper(),
                                    PriceList.is_active == True).first()
    if pl:
        item = db.query(PriceListItem).filter(PriceListItem.price_list_id == pl.id, PriceListItem.master_fg_id == master_fg_id).first()
        if item and item.rate is not None and float(item.rate) > 0:
            return {"master_fg_id": master_fg_id, "rate": float(item.rate), "source": "price_list", "price_type": pl.price_type}
    return {"master_fg_id": master_fg_id, "rate": None, "source": "none", "price_type": price_type}

# ---------- store price overrides (list / delete) ----------
@router.get("/pricing/store-overrides")
def list_store_overrides(store_id: Optional[str] = None, db: Session = Depends(get_db),
                         business_id: str = Depends(current_business_id)):
    q = db.query(StorePriceOverride).filter(StorePriceOverride.business_id == business_id)
    if store_id:
        q = q.filter(StorePriceOverride.store_id == store_id)
    rows = q.all()
    fg_ids = [r.master_fg_id for r in rows]
    fgs = {}
    if fg_ids:
        for fg in db.query(MasterFG).filter(MasterFG.id.in_(fg_ids)).all():
            fgs[fg.id] = fg
    return [{
        "id": r.id, "store_id": r.store_id, "master_fg_id": r.master_fg_id,
        "design_name": fgs.get(r.master_fg_id).design_name if fgs.get(r.master_fg_id) else "",
        "color": fgs.get(r.master_fg_id).color if fgs.get(r.master_fg_id) else "",
        "rate": float(r.rate),
    } for r in rows]


@router.delete("/pricing/store-overrides/{override_id}")
def delete_store_override(override_id: int, db: Session = Depends(get_db),
                          business_id: str = Depends(current_business_id)):
    spo = db.query(StorePriceOverride).filter(StorePriceOverride.id == override_id,
                                              StorePriceOverride.business_id == business_id).first()
    if not spo:
        raise HTTPException(404, "Store override not found")
    db.delete(spo); db.commit()
    return {"success": True}


# ---------- resolver helper (store override -> price list item) ----------
def resolve_rate_for_unit(db: Session, business_id: str, master_fg_id: int | None,
                          store_id: str | None = None, price_type: str = "RSP") -> float | None:
    """Return effective rate: store override -> price list item -> None."""
    if not master_fg_id:
        return None
    try:
        mfid = int(master_fg_id)
    except (TypeError, ValueError):
        return None
    if store_id:
        spo = db.query(StorePriceOverride).filter(
            StorePriceOverride.store_id == store_id,
            StorePriceOverride.master_fg_id == mfid,
        ).first()
        if spo and spo.rate is not None and float(spo.rate) > 0:
            return float(spo.rate)
    pl = db.query(PriceList).filter(PriceList.business_id == business_id,
                                    PriceList.price_type == price_type.upper(),
                                    PriceList.is_active == True).first()
    if pl:
        item = db.query(PriceListItem).filter(PriceListItem.price_list_id == pl.id,
                                              PriceListItem.master_fg_id == mfid).first()
        if item and item.rate is not None and float(item.rate) > 0:
            return float(item.rate)
    return None

# ---------- B2B rate resolution: buyer party -> its price list (WSP) -> rate ----------
def resolve_b2b_rate_for_buyer(db: Session, business_id: str, buyer_id: str | None,
                               buyer_name: str | None, master_fg_id: int | None) -> dict:
    """Resolve B2B rate from the buyer party's assigned price list.

    Returns {rate, source, price_list_id, price_type} or rate=None.
    """
    from ...models.master import MasterData
    if not master_fg_id:
        return {"rate": None, "source": "none", "price_list_id": None, "price_type": "WSP"}
    buyer = None
    if buyer_id:
        buyer = db.query(MasterData).filter(MasterData.id == buyer_id, MasterData.business_id == business_id,
                                            MasterData.category == "BUYER").first()
    if not buyer and buyer_name:
        buyer = db.query(MasterData).filter(MasterData.business_id == business_id,
                                            MasterData.category == "BUYER",
                                            MasterData.name == buyer_name).first()
    if buyer and buyer.price_list_id:
        pl = db.query(PriceList).filter(PriceList.id == buyer.price_list_id,
                                        PriceList.business_id == business_id).first()
        if pl:
            item = db.query(PriceListItem).filter(PriceListItem.price_list_id == pl.id,
                                                  PriceListItem.master_fg_id == master_fg_id).first()
            if item and item.rate is not None:
                return {"rate": float(item.rate), "source": "buyer_price_list",
                        "price_list_id": pl.id, "price_type": pl.price_type}
            # fallback: any WSP price list item
    pl_wsp = db.query(PriceList).filter(PriceList.business_id == business_id,
                                        PriceList.price_type == "WSP",
                                        PriceList.is_active == True).first()
    if pl_wsp:
        item = db.query(PriceListItem).filter(PriceListItem.price_list_id == pl_wsp.id,
                                              PriceListItem.master_fg_id == master_fg_id).first()
        if item and item.rate is not None:
            return {"rate": float(item.rate), "source": "wsp_price_list",
                    "price_list_id": pl_wsp.id, "price_type": "WSP"}
    return {"rate": None, "source": "none", "price_list_id": None, "price_type": "WSP"}


@router.get("/pricing/resolve-b2b")
def resolve_b2b(buyer_id: Optional[str] = None, buyer_name: Optional[str] = None,
                master_fg_id: int = 0,
                db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    return resolve_b2b_rate_for_buyer(db, business_id, buyer_id, buyer_name, master_fg_id)
