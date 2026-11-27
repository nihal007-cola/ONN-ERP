import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


AWSOLMT_STAGES = {
    1: "order_intake",
    2: "fabric_procurement",
    3: "fabric_qc",
    4: "cutting",
    5: "stitching",
    6: "finishing_washing",
    7: "final_qc",
    8: "packing",
    9: "dispatch",
}


class ProductionOrder(Base):
    __tablename__ = "production_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_tenant_po_number"),
        CheckConstraint("current_stage >= 1 AND current_stage <= 9", name="ck_po_stage_range"),
        CheckConstraint("wastage_buffer_pct >= 5.0 AND wastage_buffer_pct <= 8.0", name="ck_wastage_buffer"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True, nullable=False)
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    style_code: Mapped[str] = mapped_column(String(64), nullable=False)
    buyer_name: Mapped[str] = mapped_column(String(120), nullable=False)

    current_stage: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)  # open, in_progress, closed, cancelled
    total_ordered_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    total_completed_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wastage_buffer_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("5.00"), nullable=False)
    tolerance_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("5.00"), nullable=False)

    erpnext_docname: Mapped[str | None] = mapped_column(String(140), index=True, nullable=True)
    tally_voucher_ref: Mapped[str | None] = mapped_column(String(140), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sizes: Mapped[list["OrderSizeBreakdown"]] = relationship(
        "OrderSizeBreakdown", back_populates="order", cascade="all, delete-orphan"
    )
    ledger_entries: Mapped[list["StageLedger"]] = relationship(
        "StageLedger", back_populates="order", cascade="all, delete-orphan"
    )

    @property
    def completion_ratio(self) -> float:
        if self.total_ordered_qty <= 0:
            return 0.0
        return self.total_completed_qty / self.total_ordered_qty

    @property
    def can_close_po(self) -> bool:
        """80% Close-PO gate."""
        return self.completion_ratio >= 0.80


class OrderSizeBreakdown(Base):
    __tablename__ = "order_size_breakdowns"
    __table_args__ = (
        UniqueConstraint("order_id", "size_label", name="uq_order_size_label"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("production_orders.id"), index=True, nullable=False)
    size_label: Mapped[str] = mapped_column(String(16), nullable=False)  # XS, S, M, L, XL, XXL
    ordered_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    order: Mapped["ProductionOrder"] = relationship("ProductionOrder", back_populates="sizes")


class StageLedger(Base):
    __tablename__ = "stage_ledger"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("production_orders.id"), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_number: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_name: Mapped[str] = mapped_column(String(48), nullable=False)

    size_deltas: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)  # {"M": {"good": 50, "wastage": 2}}
    total_good_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_wastage_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    erpnext_synced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    erpnext_stock_entry: Mapped[str | None] = mapped_column(String(140), nullable=True)

    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    order: Mapped["ProductionOrder"] = relationship("ProductionOrder", back_populates="ledger_entries")
