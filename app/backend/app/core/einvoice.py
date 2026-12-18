"""Phase 5 — e-Invoicing (IRN) + e-Way Bill helpers.

Live IRP/NIC credentials are not configured yet, so generation returns
deterministic STUB values clearly tagged einvoice_status='STUB'. When real
credentials are set via Settings, the same functions are the integration
points for the NIC/ClearTax/GSP API calls.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models import Settings, EWayBill

EINVOICE_SETTING_KEYS = [
    "einvoice_enabled",
    "einvoice_gsp",            # NIC | CLEARTAX | ...
    "einvoice_client_id",
    "einvoice_client_secret",
    "einvoice_username",
    "einvoice_password",
    "eway_enabled",
    "eway_threshold",          # default 50000
]


def get_setting(db: Session, business_id: str, key: str, default: Optional[str] = None) -> Optional[str]:
    row = db.query(Settings).filter(
        Settings.business_id == business_id,
        Settings.config_key == key,
    ).first()
    return row.config_value if row and row.config_value is not None else default


def set_setting(db: Session, business_id: str, key: str, value: str, description: Optional[str] = None) -> None:
    row = db.query(Settings).filter(
        Settings.business_id == business_id,
        Settings.config_key == key,
    ).first()
    if row:
        row.config_value = value
        row.updated_at = datetime.utcnow()
    else:
        db.add(Settings(business_id=business_id, config_key=key, config_value=value, description=description))


def get_einvoice_config(db: Session, business_id: str) -> dict[str, Any]:
    cfg = {}
    for k in EINVOICE_SETTING_KEYS:
        cfg[k] = get_setting(db, business_id, k)
    cfg["enabled"] = str(cfg.get("einvoice_enabled") or "").lower() in ("1", "true", "yes", "on")
    cfg["eway_enabled"] = str(cfg.get("eway_enabled") or "").lower() in ("1", "true", "yes", "on")
    try:
        cfg["eway_threshold"] = float(cfg.get("eway_threshold") or 50000)
    except Exception:
        cfg["eway_threshold"] = 50000.0
    return cfg


def _stub_irn(order_id: int, invoice_number: Optional[str], grand_total: float) -> str:
    seed = f"{order_id}|{invoice_number}|{grand_total}"
    h = hashlib.sha256(seed.encode()).hexdigest()
    return "STUBIRN" + h[:56]  # 64-char IRN placeholder


def generate_irn(order) -> dict[str, Any]:
    """Stub IRN generation for a POSOrder. Returns einvoice fields to persist.

    Real IRP call would go here when einvoice config has live credentials.
    """
    irn = _stub_irn(order.id, order.invoice_number, float(order.grand_total or 0))
    ack_no = str(100000000000 + order.id)
    ack_date = datetime.now()
    qr_payload = json.dumps({
        "irn": irn, "invoice": order.invoice_number,
        "seller_gstin": None, "buyer_gstin": order.customer_gstin,
        "total": float(order.grand_total or 0), "ack_no": ack_no,
    }, separators=(",", ":"))
    return {
        "einvoice_irn": irn,
        "einvoice_qr": qr_payload,
        "einvoice_status": "STUB",
        "einvoice_ack_no": ack_no,
        "einvoice_ack_date": ack_date,
    }


def generate_eway_bill_stub(db: Session, business_id: str, *, pos_order_id: Optional[int] = None,
                            dispatch_ref: Optional[str] = None, payload: Optional[dict] = None,
                            generated_by: Optional[int] = None) -> EWayBill:
    """Create a stubbed e-way bill row (12-digit placeholder number)."""
    now = datetime.now()
    seed = f"{business_id}|{pos_order_id}|{dispatch_ref}|{now.isoformat()}"
    num = str(int(hashlib.sha256(seed.encode()).hexdigest()[:12], 16))[:12]
    ewb = EWayBill(
        business_id=business_id,
        pos_order_id=pos_order_id,
        dispatch_ref=dispatch_ref,
        eway_number="STUB" + num,
        eway_date=now,
        valid_until=now + timedelta(days=1),
        status="GENERATED",
        payload_json=json.dumps(payload or {}, separators=(",", ":")),
        generated_by=generated_by,
    )
    db.add(ewb)
    db.flush()
    return ewb
