from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.erpnext.client import ERPNextClient
from app.models.core import Tenant, User
from app.models.production import (
    AWSOLMT_STAGES,
    OrderSizeBreakdown,
    ProductionOrder,
    StageLedger,
)
from app.security.auth import get_current_user

router = APIRouter(prefix="/api/v1/production", tags=["production"])


class SizeQtyIn(BaseModel):
    size_label: str = Field(min_length=1, max_length=16)
    ordered_qty: int = Field(gt=0)


class CreateOrderRequest(BaseModel):
    tenant_id: UUID | None = None
    po_number: str = Field(min_length=2, max_length=64)
    style_code: str = Field(min_length=2, max_length=64)
    buyer_name: str = Field(min_length=2, max_length=120)
    wastage_buffer_pct: Decimal = Field(default=Decimal("5.00"), ge=Decimal("5.00"), le=Decimal("8.00"))
    tolerance_pct: Decimal = Field(default=Decimal("5.00"), ge=Decimal("0.00"), le=Decimal("5.00"))
    sizes: list[SizeQtyIn] = Field(min_length=1)
    sync_erpnext: bool = False


class SizeDeltaIn(BaseModel):
    good: int = Field(ge=0)
    wastage: int = Field(default=0, ge=0)


class AdvanceStageRequest(BaseModel):
    target_stage: int = Field(ge=1, le=9)
    size_deltas: dict[str, SizeDeltaIn]
    notes: str | None = None


class SizeOut(BaseModel):
    size_label: str
    ordered_qty: int
    completed_qty: int
    rejected_qty: int

    model_config = {"from_attributes": True}


class OrderOut(BaseModel):
    id: UUID
    tenant_id: UUID
    po_number: str
    style_code: str
    buyer_name: str
    current_stage: int
    stage_name: str
    status: str
    total_ordered_qty: int
    total_completed_qty: int
    completion_ratio: float
    can_close_po: bool
    wastage_buffer_pct: Decimal
    tolerance_pct: Decimal
    erpnext_docname: str | None
    sizes: list[SizeOut]

    model_config = {"from_attributes": True}


def _serialize_order(order: ProductionOrder) -> OrderOut:
    return OrderOut(
        id=order.id,
        tenant_id=order.tenant_id,
        po_number=order.po_number,
        style_code=order.style_code,
        buyer_name=order.buyer_name,
        current_stage=order.current_stage,
        stage_name=AWSOLMT_STAGES[order.current_stage],
        status=order.status,
        total_ordered_qty=order.total_ordered_qty,
        total_completed_qty=order.total_completed_qty,
        completion_ratio=round(order.completion_ratio, 4),
        can_close_po=order.can_close_po,
        wastage_buffer_pct=order.wastage_buffer_pct,
        tolerance_pct=order.tolerance_pct,
        erpnext_docname=order.erpnext_docname,
        sizes=[SizeOut.model_validate(s) for s in order.sizes],
    )


def _resolve_tenant(user: User, requested_tenant_id: UUID | None, db: Session) -> Tenant:
    tenant_id = requested_tenant_id if (user.role == "superadmin" and requested_tenant_id) else user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="tenant_id is required")
    tenant = db.get(Tenant, tenant_id)
    if not tenant or not tenant.is_active:
        raise HTTPException(status_code=404, detail="Active tenant not found")
    return tenant


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: CreateOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tenant = _resolve_tenant(user, payload.tenant_id, db)

    if db.scalar(
        select(ProductionOrder).where(
            ProductionOrder.tenant_id == tenant.id,
            ProductionOrder.po_number == payload.po_number.strip(),
        )
    ):
        raise HTTPException(status_code=409, detail="PO number already exists for this tenant")

    total_qty = sum(s.ordered_qty for s in payload.sizes)
    order = ProductionOrder(
        tenant_id=tenant.id,
        po_number=payload.po_number.strip(),
        style_code=payload.style_code.strip(),
        buyer_name=payload.buyer_name.strip(),
        current_stage=1,
        status="open",
        total_ordered_qty=total_qty,
        wastage_buffer_pct=payload.wastage_buffer_pct,
        tolerance_pct=payload.tolerance_pct,
        created_by=user.id,
    )
    for s in payload.sizes:
        order.sizes.append(OrderSizeBreakdown(size_label=s.size_label.upper().strip(), ordered_qty=s.ordered_qty))

    if payload.sync_erpnext:
        client = ERPNextClient(site_name=tenant.erpnext_site_name)
        try:
            doc = await client.create_doc(
                "ToDo",
                {"description": f"ONNerp PO {order.po_number} | Style {order.style_code} | Qty {total_qty}"},
            )
            order.erpnext_docname = doc.get("name")
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"ERPNext sync failed: {e}")

    db.add(order)
    db.flush()

    ledger = StageLedger(
        order_id=order.id,
        version=1,
        stage_number=1,
        stage_name=AWSOLMT_STAGES[1],
        size_deltas={s.size_label: {"ordered": s.ordered_qty} for s in order.sizes},
        total_good_qty=0,
        total_wastage_qty=0,
        notes="Initial PO intake",
        erpnext_synced=bool(order.erpnext_docname),
        recorded_by=user.id,
    )
    db.add(ledger)
    db.commit()
    db.refresh(order)
    return _serialize_order(order)


@router.get("/orders", response_model=list[OrderOut])
def list_orders(
    tenant_id: UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(ProductionOrder).options(selectinload(ProductionOrder.sizes))
    if user.role != "superadmin":
        stmt = stmt.where(ProductionOrder.tenant_id == user.tenant_id)
    elif tenant_id:
        stmt = stmt.where(ProductionOrder.tenant_id == tenant_id)
    orders = db.scalars(stmt.order_by(ProductionOrder.created_at.desc())).all()
    return [_serialize_order(o) for o in orders]


@router.post("/orders/{order_id}/advance", response_model=OrderOut)
def advance_stage(
    order_id: UUID,
    payload: AdvanceStageRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.scalar(
        select(ProductionOrder)
        .options(selectinload(ProductionOrder.sizes))
        .where(ProductionOrder.id == order_id)
    )
    if not order:
        raise HTTPException(status_code=404, detail="Production order not found")
    if user.role != "superadmin" and order.tenant_id != user.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")
    if order.status == "closed":
        raise HTTPException(status_code=400, detail="Cannot advance a closed PO")
    if payload.target_stage < order.current_stage or payload.target_stage > order.current_stage + 1:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid stage transition from {order.current_stage} to {payload.target_stage}",
        )

    size_map = {s.size_label: s for s in order.sizes}
    tolerance_factor = Decimal("1") + (order.tolerance_pct / Decimal("100"))
    total_good = 0
    total_wastage = 0
    serialized_deltas: dict[str, dict[str, int]] = {}

    for raw_label, delta in payload.size_deltas.items():
        label = raw_label.upper().strip()
        if label not in size_map:
            raise HTTPException(status_code=400, detail=f"Unknown size '{label}' for this PO")
        size_row = size_map[label]
        max_allowed = int(Decimal(size_row.ordered_qty) * tolerance_factor)
        if delta.good > max_allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Size {label} good qty ({delta.good}) exceeds +{order.tolerance_pct}% guardrail ({max_allowed})",
            )
        if payload.target_stage >= 8:
            size_row.completed_qty = delta.good
        size_row.rejected_qty += delta.wastage
        total_good += delta.good
        total_wastage += delta.wastage
        serialized_deltas[label] = {"good": delta.good, "wastage": delta.wastage}

    order.current_stage = payload.target_stage
    order.status = "in_progress"
    if payload.target_stage >= 8:
        order.total_completed_qty = sum(s.completed_qty for s in order.sizes)

    next_version = (
        db.scalar(select(func.coalesce(func.max(StageLedger.version), 0)).where(StageLedger.order_id == order.id)) + 1
    )
    db.add(
        StageLedger(
            order_id=order.id,
            version=next_version,
            stage_number=payload.target_stage,
            stage_name=AWSOLMT_STAGES[payload.target_stage],
            size_deltas=serialized_deltas,
            total_good_qty=total_good,
            total_wastage_qty=total_wastage,
            notes=payload.notes,
            recorded_by=user.id,
        )
    )
    db.commit()
    db.refresh(order)
    return _serialize_order(order)


@router.post("/orders/{order_id}/close", response_model=OrderOut)
def close_order(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.scalar(
        select(ProductionOrder)
        .options(selectinload(ProductionOrder.sizes))
        .where(ProductionOrder.id == order_id)
    )
    if not order:
        raise HTTPException(status_code=404, detail="Production order not found")
    if user.role != "superadmin" and order.tenant_id != user.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")
    if not order.can_close_po:
        raise HTTPException(
            status_code=400,
            detail=f"80% Close-PO gate not met (current completion: {round(order.completion_ratio * 100, 1)}%)",
        )

    order.status = "closed"
    order.closed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return _serialize_order(order)
