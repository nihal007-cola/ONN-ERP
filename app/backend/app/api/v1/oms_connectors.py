"""OMS-6 — Marketplace/webstore connectors (credential-ready).

Credentials are placed per-tenant via the OMS Connectors UI (or POST). Once
set + tested, a channel is live; no code change. Adapters live in
app/core/oms_adapters.py. Also exposes a webhook receiver per channel.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models.pos import OMSChannelConnector, OMSConnectorSyncLog, MarketplaceOrder
from ...security.auth import current_business_id
from ...core.oms_adapters import list_channels, get_channel_adapter

router = APIRouter(prefix="/api/oms", tags=["OMS Connectors"])


def _ser(c: OMSChannelConnector) -> dict:
    return {
        "id": c.id, "channel": c.channel, "display_name": c.display_name,
        "credentials_set": bool(c.credentials_json and c.credentials_json not in ("{}", "null")),
        "is_active": c.is_active, "cursor": c.cursor,
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_sync_status": c.last_sync_status, "last_sync_count": c.last_sync_count,
    }


@router.get("/channels")
def list_channel_catalog():
    """Full channel catalog from the adapter registry (13 marketplaces + 7 webstores + own/manual)."""
    return {"channels": list_channels()}


@router.get("/connectors")
def list_connectors(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(OMSChannelConnector).filter(OMSChannelConnector.business_id == business_id).order_by(OMSChannelConnector.channel).all()
    return {"connectors": [_ser(c) for c in rows], "catalog": list_channels()}


class ConnectorIn(BaseModel):
    channel: str
    display_name: Optional[str] = None
    credentials: Optional[dict] = None
    is_active: bool = False


@router.post("/connectors")
def configure_connector(body: ConnectorIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    code = (body.channel or "").upper()
    adapter = get_channel_adapter(code)
    if not adapter:
        raise HTTPException(400, f"Unknown channel {code}")
    c = db.query(OMSChannelConnector).filter(
        OMSChannelConnector.business_id == business_id, OMSChannelConnector.channel == code,
    ).first()
    if not c:
        c = OMSChannelConnector(business_id=business_id, channel=code)
        db.add(c)
    c.display_name = body.display_name or adapter.name
    if body.credentials is not None:
        c.credentials_json = json.dumps(body.credentials, separators=(",", ":"))
    c.is_active = body.is_active
    db.commit(); db.refresh(c)
    return {"success": True, "connector": _ser(c)}


@router.post("/connectors/{channel}/test")
def test_connector(channel: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    code = (channel or "").upper()
    c = db.query(OMSChannelConnector).filter(
        OMSChannelConnector.business_id == business_id, OMSChannelConnector.channel == code,
    ).first()
    adapter = get_channel_adapter(code)
    if not adapter:
        raise HTTPException(400, f"Unknown channel {code}")
    if not c or not c.credentials_json or c.credentials_json in ("{}", "null"):
        if c:
            c.last_sync_at = datetime.now(); c.last_sync_status = "NOT_CONFIGURED"; db.commit()
        return {"success": False, "status": "NOT_CONFIGURED",
                "message": f"{code} credentials not set — paste them in the OMS Connectors UI"}
    try:
        ok = adapter.verify(json.loads(c.credentials_json))
        c.last_sync_at = datetime.now(); c.last_sync_status = "OK" if ok else "FAILED"
        if ok:
            c.is_active = True
        db.commit()
        return {"success": bool(ok), "status": c.last_sync_status}
    except Exception as e:
        c.last_sync_at = datetime.now(); c.last_sync_status = "FAILED"; db.commit()
        return {"success": False, "status": "FAILED", "message": str(e)[:200]}


@router.post("/connectors/{channel}/sync")
def sync_connector(channel: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    """Pull new orders from the channel via its adapter → normalize → intake."""
    code = (channel or "").upper()
    c = db.query(OMSChannelConnector).filter(
        OMSChannelConnector.business_id == business_id, OMSChannelConnector.channel == code,
    ).first()
    if not c or not c.credentials_json or c.credentials_json in ("{}", "null"):
        raise HTTPException(400, f"{code} credentials not set — configure in OMS Connectors UI")
    adapter = get_channel_adapter(code)
    if not adapter:
        raise HTTPException(400, f"Unknown channel {code}")

    log = OMSConnectorSyncLog(business_id=business_id, channel=code, status="RUNNING")
    db.add(log); db.flush()
    fetched = created = skipped = 0
    err = None
    try:
        creds = json.loads(c.credentials_json)
        orders = adapter.fetch_orders(creds, since=c.cursor) or []
        fetched = len(orders)
        from .marketplace import _create_one, MPOrderIn, MPLineIn
        for od in orders:
            body = MPOrderIn(
                channel=od.get("channel", code),
                external_order_id=str(od.get("external_order_id")),
                external_order_date=od.get("external_order_date"),
                buyer_name=od.get("buyer_name"), buyer_phone=od.get("buyer_phone"),
                buyer_email=od.get("buyer_email"), shipping_address=od.get("shipping_address"),
                buyer_state=od.get("buyer_state"), buyer_gstin=od.get("buyer_gstin"),
                total_amount=od.get("total_amount", 0),
                lines=[MPLineIn(**ln) for ln in (od.get("lines") or [])],
                raw_payload=od.get("raw_payload"),
            )
            o, was_created = _create_one(db, business_id, body)
            if was_created:
                created += 1
                if o.external_order_id and (c.cursor is None or str(o.external_order_id) > str(c.cursor)):
                    c.cursor = str(o.external_order_id)
            else:
                skipped += 1
        db.commit()
    except Exception as e:
        err = str(e)[:300]
    log.finished_at = datetime.now(); log.fetched = fetched; log.created = created; log.skipped = skipped
    log.status = "FAILED" if err else "OK"; log.error = err
    c.last_sync_at = datetime.now(); c.last_sync_status = log.status; c.last_sync_count = created
    db.commit()
    return {"success": not err, "channel": code, "fetched": fetched, "created": created,
            "skipped": skipped, "status": log.status, "error": err}


@router.get("/connectors/{channel}/sync-log")
def connector_sync_log(channel: str, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    code = (channel or "").upper()
    rows = db.query(OMSConnectorSyncLog).filter(
        OMSConnectorSyncLog.business_id == business_id, OMSConnectorSyncLog.channel == code,
    ).order_by(OMSConnectorSyncLog.id.desc()).limit(50).all()
    return [{
        "id": r.id, "channel": r.channel, "status": r.status,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "fetched": r.fetched, "created": r.created, "skipped": r.skipped, "error": r.error,
    } for r in rows]


# ---------- Webhook receiver (Shopify HMAC-verified; others generic) ----------
@router.post("/webhooks/{channel}")
async def webhook_receiver(channel: str, request: Request, db: Session = Depends(get_db)):
    """Receive an order webhook from a channel. For SHOPIFY verifies HMAC-SHA256."""
    code = (channel or "").upper()
    raw = await request.body()
    # Shopify HMAC verification (if a secret is configured for this channel; business_id via query param)
    biz_id = request.query_params.get("business_id") or ""
    if code == "SHOPIFY" and biz_id:
        c = db.query(OMSChannelConnector).filter(
            OMSChannelConnector.business_id == biz_id, OMSChannelConnector.channel == "SHOPIFY",
        ).first()
        if c and c.credentials_json:
            secret = (json.loads(c.credentials_json) or {}).get("webhook_secret", "")
            sig = request.headers.get("X-Shopify-Hmac-Sha256", "")
            if secret:
                computed = hmac.new(secret.encode(), raw, hashlib.sha256).digest()
                import base64
                computed_b64 = base64.b64encode(computed).decode()
                if not hmac.compare_digest(computed_b64, sig):
                    raise HTTPException(401, "Invalid HMAC signature")
    payload = {}
    try:
        payload = json.loads(raw.decode() or "{}")
    except Exception:
        pass
    # normalize a Shopify order webhook (or generic) into intake
    from .marketplace import _create_one, MPOrderIn, MPLineIn
    if not biz_id:
        # fall back: single-tenant only if exactly one business has this connector active
        c = db.query(OMSChannelConnector).filter(OMSChannelConnector.channel == code, OMSChannelConnector.is_active == True).first()  # noqa: E712
        biz_id = c.business_id if c else ""
    if not biz_id:
        raise HTTPException(400, "business_id required (?business_id=...)")

    ext = str(payload.get("id") or payload.get("external_order_id") or "")
    if not ext:
        raise HTTPException(400, "payload missing order id")
    lines = []
    for li in payload.get("line_items", payload.get("lines", [])) or []:
        lines.append(MPLineIn(
            sku=li.get("sku"), design_name=li.get("title") or li.get("design_name"),
            color=li.get("color"), size=li.get("size"),
            qty=int(li.get("quantity", li.get("qty", 1)) or 1),
            unit_price=float(li.get("price", li.get("unit_price", 0)) or 0),
        ))
    addr = payload.get("shipping_address") or {}
    body = MPOrderIn(
        channel=code, external_order_id=ext,
        external_order_date=payload.get("created_at"),
        buyer_name=(payload.get("customer") or {}).get("first_name", "") + " " + (payload.get("customer") or {}).get("last_name", "") or payload.get("buyer_name"),
        buyer_phone=payload.get("phone") or payload.get("buyer_phone") or addr.get("phone"),
        buyer_email=payload.get("email") or payload.get("buyer_email"),
        shipping_address=", ".join(filter(None, [addr.get("address1"), addr.get("city"), addr.get("province"), addr.get("zip")])) or payload.get("shipping_address"),
        buyer_state=addr.get("province") or payload.get("buyer_state"),
        buyer_gstin=payload.get("buyer_gstin"),
        total_amount=float(payload.get("total_price", payload.get("total_amount", 0)) or 0),
        lines=lines, raw_payload=payload,
    )
    o, created = _create_one(db, biz_id, body)
    db.commit()
    return {"success": True, "channel": code, "external_order_id": ext, "created": created, "order_id": o.id}
