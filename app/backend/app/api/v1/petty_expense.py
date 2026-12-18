"""PO4.5 — Store petty expenses (Ginesys parity).

Till-level petty cash expenses: recorded against a store and (optionally) an
open POS session. Cash-paid petty expenses reduce the expected till cash in the
shift X/Z reconciliation.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import Store, User
from ...models.pos import POSPettyExpense, POSSession
from ...security.auth import get_current_user, current_business_id

router = APIRouter(prefix="/api", tags=["POS Petty Expenses"])


class PettyExpenseIn(BaseModel):
    store_id: str
    session_id: Optional[int] = None
    category: str
    amount: float
    payment_method: str = "CASH"  # CASH | UPI | CARD
    paid_to: Optional[str] = None
    reference: Optional[str] = None
    notes: Optional[str] = None


def _serialize(e: POSPettyExpense) -> dict:
    return {
        "id": e.id, "store_id": e.store_id, "session_id": e.session_id,
        "expense_date": e.expense_date.isoformat() if e.expense_date else None,
        "category": e.category, "amount": float(e.amount or 0),
        "payment_method": e.payment_method, "paid_to": e.paid_to,
        "reference": e.reference, "notes": e.notes,
        "created_by": e.created_by,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


@router.post("/pos/petty-expenses")
def create_petty_expense(
    body: PettyExpenseIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    business_id: str = Depends(current_business_id),
):
    if body.amount <= 0:
        raise HTTPException(400, "amount must be > 0")
    if not body.category:
        raise HTTPException(400, "category required")
    st = db.query(Store).filter(Store.id == body.store_id, Store.business_id == business_id).first()
    if not st:
        raise HTTPException(404, "Store not found")
    sess = None
    if body.session_id:
        sess = db.query(POSSession).filter(
            POSSession.id == body.session_id, POSSession.business_id == business_id,
            POSSession.store_id == body.store_id,
        ).first()
        if not sess:
            raise HTTPException(404, "Session not found for this store")
    else:
        # attach to the current OPEN session for the store, if any
        sess = db.query(POSSession).filter(
            POSSession.business_id == business_id, POSSession.store_id == body.store_id,
            POSSession.status == "OPEN",
        ).order_by(POSSession.id.desc()).first()

    row = POSPettyExpense(
        business_id=business_id, store_id=body.store_id,
        session_id=sess.id if sess else None,
        category=body.category, amount=body.amount,
        payment_method=(body.payment_method or "CASH").upper(),
        paid_to=body.paid_to, reference=body.reference, notes=body.notes,
        created_by=user.id,
    )
    db.add(row); db.commit(); db.refresh(row)
    return {"success": True, "expense": _serialize(row)}


@router.get("/pos/petty-expenses")
def list_petty_expenses(
    session_id: Optional[int] = None,
    store_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    q = db.query(POSPettyExpense).filter(POSPettyExpense.business_id == business_id)
    if session_id is not None:
        q = q.filter(POSPettyExpense.session_id == session_id)
    if store_id:
        q = q.filter(POSPettyExpense.store_id == store_id)
    if date_from:
        q = q.filter(POSPettyExpense.expense_date >= datetime.fromisoformat(date_from))
    if date_to:
        q = q.filter(POSPettyExpense.expense_date <= datetime.fromisoformat(date_to))
    rows = q.order_by(POSPettyExpense.id.desc()).limit(500).all()
    return [_serialize(r) for r in rows]


@router.delete("/pos/petty-expenses/{expense_id}")
def delete_petty_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    row = db.query(POSPettyExpense).filter(
        POSPettyExpense.id == expense_id, POSPettyExpense.business_id == business_id,
    ).first()
    if not row:
        raise HTTPException(404, "Expense not found")
    # allow delete only if the linked session is still OPEN (or no session)
    if row.session_id:
        sess = db.query(POSSession).filter(POSSession.id == row.session_id).first()
        if sess and sess.status != "OPEN":
            raise HTTPException(400, "Cannot delete expense of a CLOSED session")
    db.delete(row); db.commit()
    return {"success": True, "deleted_id": expense_id}


@router.get("/pos/petty-expenses/session/{session_id}/total")
def session_petty_total(
    session_id: int,
    db: Session = Depends(get_db),
    business_id: str = Depends(current_business_id),
):
    rows = db.query(POSPettyExpense).filter(
        POSPettyExpense.business_id == business_id,
        POSPettyExpense.session_id == session_id,
    ).all()
    cash_out = round(sum(float(r.amount or 0) for r in rows if (r.payment_method or "CASH").upper() == "CASH"), 2)
    total = round(sum(float(r.amount or 0) for r in rows), 2)
    return {"session_id": session_id, "cash_petty_out": cash_out, "total_petty": total, "count": len(rows)}
