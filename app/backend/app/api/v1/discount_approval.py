"""PO4.3 — Manual discount with OTP approval (Ginesys parity).

Cashier requests a discount (line- or bill-level) -> 6-digit OTP generated and
bound to a cart hash -> manager (admin | store_manager | manager) approves with
the OTP -> the approved discount is consumed by pos_sale exactly once.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import User
from ...models.pos import POSDiscountApproval
from ...security.auth import (
    get_current_user,
    current_business_id,
    _generate_otp,
    _hash_otp,
    _check_otp,
)

router = APIRouter(prefix="/api", tags=["POS Discount Approval"])

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
APPROVER_ROLES = {"admin", "store_manager", "manager"}


def _cart_hash(lines: list[dict]) -> str:
    """Deterministic hash of the cart (barcode+qty) so approval is bound to it."""
    norm = sorted(
        [{"b": l.get("barcode") or l.get("barcode_id"), "q": int(l.get("qty") or 1)} for l in lines],
        key=lambda x: (x["b"] or "", x["q"]),
    )
    return hashlib.sha256(json.dumps(norm, separators=(",", ":")).encode()).hexdigest()


class DiscountRequestIn(BaseModel):
    store_id: str
    barcode: Optional[str] = None  # None = bill-level
    discount_type: str = "PCT"     # PCT | AMOUNT
    discount_value: float
    lines: list[dict]
    reason: Optional[str] = None


class DiscountApproveIn(BaseModel):
    request_id: int
    otp: str


class DiscountRejectIn(BaseModel):
    request_id: int
    reason: Optional[str] = None


class DiscountConsumeIn(BaseModel):
    request_id: int
    lines: list[dict]


@router.post("/pos/discount/request")
def request_discount(
    body: DiscountRequestIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    if body.discount_type not in ("PCT", "AMOUNT"):
        raise HTTPException(400, "discount_type must be PCT or AMOUNT")
    if body.discount_value <= 0:
        raise HTTPException(400, "discount_value must be > 0")

    otp = _generate_otp()
    row = POSDiscountApproval(
        business_id=business_id,
        store_id=body.store_id,
        requested_by=user.id,
        barcode=body.barcode,
        discount_type=body.discount_type,
        discount_value=body.discount_value,
        cart_hash=_cart_hash(body.lines),
        reason=body.reason,
        status="PENDING",
        otp_hash=_hash_otp(otp),
        attempts=0,
        expires_at=datetime.now() + timedelta(minutes=OTP_EXPIRY_MINUTES),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    # OTP delivery to the approving manager is via the store manager on record;
    # no staff SMS/email channel wired yet, so the OTP is surfaced for the
    # manager screen / dev verification.
    return {
        "success": True,
        "request_id": row.id,
        "expires_at": row.expires_at.isoformat(),
        "status": row.status,
        "otp_debug": otp,
    }


@router.post("/pos/discount/approve")
def approve_discount(
    body: DiscountApproveIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    role = (getattr(user, "role", None) or "").lower()
    if role not in APPROVER_ROLES:
        raise HTTPException(403, "Only a manager or admin can approve discounts")

    row = db.query(POSDiscountApproval).filter(
        POSDiscountApproval.id == body.request_id,
        POSDiscountApproval.business_id == business_id,
    ).first()
    if not row:
        raise HTTPException(404, "Discount request not found")
    if row.status != "PENDING":
        raise HTTPException(400, f"Request is {row.status}")
    if row.requested_by == user.id:
        raise HTTPException(403, "Approver cannot approve their own discount request")
    if row.expires_at and row.expires_at < datetime.now():
        row.status = "EXPIRED"
        db.commit()
        raise HTTPException(400, "OTP expired")
    if (row.attempts or 0) >= OTP_MAX_ATTEMPTS:
        raise HTTPException(400, "Max OTP attempts exceeded")
    row.attempts = (row.attempts or 0) + 1
    if not _check_otp(body.otp, row.otp_hash):
        db.commit()
        raise HTTPException(400, "Invalid OTP")

    row.status = "APPROVED"
    row.approver_id = user.id
    row.approved_at = datetime.now()
    db.commit()
    return {
        "success": True,
        "request_id": row.id,
        "status": row.status,
        "discount_type": row.discount_type,
        "discount_value": float(row.discount_value or 0),
    }


@router.post("/pos/discount/reject")
def reject_discount(
    body: DiscountRejectIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    role = (getattr(user, "role", None) or "").lower()
    if role not in APPROVER_ROLES:
        raise HTTPException(403, "Only a manager or admin can reject discounts")
    row = db.query(POSDiscountApproval).filter(
        POSDiscountApproval.id == body.request_id,
        POSDiscountApproval.business_id == business_id,
    ).first()
    if not row:
        raise HTTPException(404, "Discount request not found")
    if row.status != "PENDING":
        raise HTTPException(400, f"Request is {row.status}")
    row.status = "REJECTED"
    if body.reason:
        row.reason = (row.reason or "") + f" | rejected: {body.reason}"
    db.commit()
    return {"success": True, "request_id": row.id, "status": row.status}


@router.post("/pos/discount/consume")
def consume_discount(
    body: DiscountConsumeIn,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    """Internal helper endpoint — pos_sale calls the same logic directly."""
    row = db.query(POSDiscountApproval).filter(
        POSDiscountApproval.id == body.request_id,
        POSDiscountApproval.business_id == business_id,
    ).first()
    if not row:
        raise HTTPException(404, "Discount request not found")
    if row.status != "APPROVED":
        raise HTTPException(400, f"Request is {row.status}")
    if _cart_hash(body.lines) != row.cart_hash:
        raise HTTPException(400, "Cart does not match the approved request")
    row.status = "USED"
    row.used_at = datetime.now()
    db.commit()
    return {"success": True, "request_id": row.id, "status": row.status}


@router.get("/pos/discount/approvals")
def list_discount_approvals(
    status: Optional[str] = None,
    store_id: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(POSDiscountApproval).filter(POSDiscountApproval.business_id == business_id)
    if status:
        q = q.filter(POSDiscountApproval.status == status)
    if store_id:
        q = q.filter(POSDiscountApproval.store_id == store_id)
    rows = q.order_by(POSDiscountApproval.id.desc()).limit(200).all()
    return [{
        "id": r.id, "store_id": r.store_id, "barcode": r.barcode,
        "discount_type": r.discount_type, "discount_value": float(r.discount_value or 0),
        "reason": r.reason, "status": r.status,
        "requested_by": r.requested_by, "approver_id": r.approver_id,
        "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        "approved_at": r.approved_at.isoformat() if r.approved_at else None,
        "used_at": r.used_at.isoformat() if r.used_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


def consume_approved_discount(db: Session, business_id: str, request_id: int, lines: list[dict]):
    """Reusable helper for pos_sale. Raises HTTPException on any mismatch.
    Returns the POSDiscountApproval row on success (already marked USED)."""
    row = db.query(POSDiscountApproval).filter(
        POSDiscountApproval.id == request_id,
        POSDiscountApproval.business_id == business_id,
    ).first()
    if not row:
        raise HTTPException(404, "Discount approval not found")
    if row.status != "APPROVED":
        raise HTTPException(400, f"Discount approval is {row.status}")
    if _cart_hash(lines) != row.cart_hash:
        raise HTTPException(400, "Cart does not match the approved request")
    row.status = "USED"
    row.used_at = datetime.now()
    return row
