"""OMS-5 — Courier / AWB / pickup + tracking push-back.

Credential-ready: couriers are configured per-tenant via the OMS Couriers UI.
- Shiprocket adapter (auto-AWB) — code-complete, goes live when creds are set.
- Delhivery / Blue Dart / FedEx — adapter seams.
- Manual AWB fallback always available.
- Ship endpoint: assigns AWB -> marks SHIPPED -> tracking push-back (stub).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import User
from ...models.pos import MarketplaceOrder, OMSCourier, InventoryReservation
from ...models import FGUnit
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api/oms", tags=["OMS Couriers"])

COURIER_CODES = ["SHIPROCKET", "DELHIVERY", "BLUEDART", "FEDEX", "MANUAL"]


class CourierIn(BaseModel):
    courier_code: str
    display_name: Optional[str] = None
    credentials: Optional[dict] = None
    auto_awb: bool = False
    is_active: bool = False


def _ser_courier(c: OMSCourier) -> dict:
    creds_set = bool(c.credentials_json and c.credentials_json not in ("{}", "null"))
    return {
        "id": c.id, "courier_code": c.courier_code, "display_name": c.display_name,
        "credentials_set": creds_set,   # never expose actual creds
        "is_active": c.is_active, "auto_awb": c.auto_awb,
        "last_test_at": c.last_test_at.isoformat() if c.last_test_at else None,
        "last_test_status": c.last_test_status,
    }


@router.get("/couriers")
def list_couriers(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(OMSCourier).filter(OMSCourier.business_id == business_id).order_by(OMSCourier.id.asc()).all()
    return [_ser_courier(c) for c in rows]


@router.post("/couriers")
def configure_courier(body: CourierIn, db: Session = Depends(get_db),
                      business_id: str = Depends(current_business_id)):
    code = (body.courier_code or "").upper()
    if code not in COURIER_CODES:
        raise HTTPException(400, f"courier_code must be one of {COURIER_CODES}")
    c = db.query(OMSCourier).filter(OMSCourier.business_id == business_id, OMSCourier.courier_code == code).first()
    if not c:
        c = OMSCourier(business_id=business_id, courier_code=code)
        db.add(c)
    c.display_name = body.display_name or code
    if body.credentials is not None:
        c.credentials_json = json.dumps(body.credentials, separators=(",", ":"))
    c.auto_awb = body.auto_awb
    c.is_active = body.is_active
    db.commit(); db.refresh(c)
    return {"success": True, "courier": _ser_courier(c)}


@router.post("/couriers/{courier_code}/test")
def test_courier(courier_code: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Test connection. Without creds -> NOT_CONFIGURED. With creds -> adapter verify."""
    code = (courier_code or "").upper()
    c = db.query(OMSCourier).filter(OMSCourier.business_id == business_id, OMSCourier.courier_code == code).first()
    if not c or not c.credentials_json or c.credentials_json in ("{}", "null"):
        if c:
            c.last_test_at = datetime.now(); c.last_test_status = "NOT_CONFIGURED"; db.commit()
        return {"success": False, "status": "NOT_CONFIGURED",
                "message": f"{code} credentials not set — paste credentials in the OMS Couriers UI"}
    try:
        from ...core.oms_adapters import get_adapter
        adapter = get_adapter(code)
        ok = adapter.verify(json.loads(c.credentials_json))
        c.last_test_at = datetime.now(); c.last_test_status = "OK" if ok else "FAILED"
        if ok:
            c.is_active = True
        db.commit()
        return {"success": bool(ok), "status": c.last_test_status}
    except Exception as e:
        c.last_test_at = datetime.now(); c.last_test_status = "FAILED"; db.commit()
        return {"success": False, "status": "FAILED", "message": str(e)[:200]}


class AwbIn(BaseModel):
    awb: str
    courier_code: Optional[str] = "MANUAL"


@router.post("/orders/{order_id}/awb")
def set_awb(order_id: int, body: AwbIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Manual AWB assignment (fallback) — sets awb + courier on the OMS order."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    o.awb = body.awb
    o.courier_name = (body.courier_code or "MANUAL").upper()
    db.commit()
    return {"success": True, "order_id": o.id, "awb": o.awb, "courier_name": o.courier_name}


@router.post("/orders/{order_id}/book-awb")
def book_awb(order_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Auto-AWB via the configured courier (Shiprocket first). Falls back to manual if not configured."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    # pick an active auto_awb courier
    c = db.query(OMSCourier).filter(
        OMSCourier.business_id == business_id, OMSCourier.is_active == True, OMSCourier.auto_awb == True,  # noqa: E712
    ).order_by(OMSCourier.id.asc()).first()
    if not c or not c.credentials_json or c.credentials_json in ("{}", "null"):
        raise HTTPException(400, "No courier configured for auto-AWB — configure one in OMS Couriers, or use manual AWB (/awb)")
    try:
        from ...core.oms_adapters import get_adapter
        adapter = get_adapter(c.courier_code)
        res = adapter.book_awb(json.loads(c.credentials_json), o)
        o.awb = res.get("awb"); o.courier_name = c.courier_code
        db.commit()
        return {"success": True, "order_id": o.id, "awb": o.awb, "courier_name": o.courier_name}
    except Exception as e:
        raise HTTPException(400, f"AWB booking failed: {str(e)[:200]}")


@router.post("/orders/{order_id}/ship")
def ship_order(order_id: int, db: Session = Depends(get_db),
               user: User = Depends(get_current_user), business_id: str = Depends(current_business_id)):
    """Mark SHIPPED: requires PACKED, AWB set. Marks reserved units SOLD + tracking push-back (stub)."""
    o = db.query(MarketplaceOrder).filter(MarketplaceOrder.id == order_id, MarketplaceOrder.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "OMS order not found")
    if o.status != "PACKED":
        raise HTTPException(400, f"Cannot ship from status {o.status} — must be PACKED")
    if not o.awb:
        raise HTTPException(400, "AWB required before shipping — set manual AWB or book-awb")
    # reserved units -> SOLD
    res = db.query(InventoryReservation).filter(
        InventoryReservation.business_id == business_id, InventoryReservation.reference_type == "OMS",
        InventoryReservation.reference_id == str(o.id), InventoryReservation.status == "ACTIVE",
    ).all()
    for r in res:
        u = db.query(FGUnit).filter(FGUnit.barcode_id == r.barcode, FGUnit.business_id == business_id).first()
        if u:
            u.status = "SOLD"
        r.status = "CONSUMED"
    o.status = "SHIPPED"
    o.processed_at = datetime.now()
    db.commit()
    # tracking push-back to channel (stub — adapter seam)
    push_result = None
    try:
        from ...core.oms_adapters import get_channel_adapter
        ch_adapter = get_channel_adapter(o.channel)
        if ch_adapter:
            # channel creds come from the OMS-6 connector store; until set, pass {} (stub)
            _creds = {}
            try:
                from ...models.pos import OMSChannelConnector
                _conn = db.query(OMSChannelConnector).filter(
                    OMSChannelConnector.business_id == business_id,
                    OMSChannelConnector.channel == (o.channel or "").upper(),
                ).first()
                if _conn and _conn.credentials_json:
                    import json as _json
                    _creds = _json.loads(_conn.credentials_json)
            except Exception:
                _creds = {}
            push_result = ch_adapter.push_status(_creds, o, "SHIPPED", awb=o.awb, courier=o.courier_name)
    except Exception as e:
        push_result = {"pushed": False, "reason": str(e)[:120]}
    return {"success": True, "order_id": o.id, "status": o.status, "awb": o.awb,
            "courier_name": o.courier_name, "tracking_push": push_result}
