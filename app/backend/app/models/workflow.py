from sqlalchemy import text, Column, Integer, String, Float, DateTime, JSON, Text, Boolean, ForeignKey, Index, Numeric, func, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from ..db.database import Base
import uuid

class BuyerOrder(Base):
    __tablename__ = "buyer_orders"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    buyer_name = Column(String(200), nullable=False)
    buyer_order_no = Column(String(100), nullable=False)
    order_date = Column(DateTime, nullable=False)
    delivery_date = Column(DateTime, nullable=True)
    lead_time = Column(Integer, default=0)
    status = Column(String(30), default="DRAFT")
    total_fgs = Column(Integer, default=0)
    bom_status = Column(String(30), default="PENDING")
    rm_status = Column(String(30), default="PENDING")
    grn_status = Column(String(30), default="PENDING")
    issue_status = Column(String(30), default="PENDING")
    fg_production_status = Column(String(30), default="PENDING")
    current_stage = Column(String(50), default="BUYER_ORDER")
    version = Column(Integer, default=1)
    created_date = Column(DateTime, server_default=func.now())
    updated_date = Column(DateTime, onupdate=func.now())
    extra_data = Column(JSON, nullable=True)
    created_by = Column(String(100), nullable=True)
    
    __table_args__ = (
        UniqueConstraint('business_id', 'buyer_order_id', name='uq_bo_business_order_id'),
        Index('idx_bo_buyer', 'buyer_name'),
        Index('idx_bo_status', 'status'),
        Index('idx_bo_stage', 'current_stage'),
        Index('idx_bo_order_no', 'buyer_order_no'),
    )

# ==============================================================
# MODULE 5: ACTIVITY LEDGER (Immutable Audit Trail)
# ==============================================================
class ActivityLedger(Base):
    __tablename__ = "activity_ledger"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    timestamp = Column(DateTime, server_default=func.now(), index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    activity_type = Column(String(50), nullable=False, index=True)
    status = Column(String(30), nullable=False, index=True)
    buyer_name = Column(String(200), nullable=True)
    buyer_order_no = Column(String(100), nullable=True)
    order_date = Column(DateTime, nullable=True)
    created_date = Column(DateTime, nullable=True)
    qty = Column(Numeric(15, 4), default=0)
    size = Column(String(20), nullable=True)
    color = Column(String(50), nullable=True)
    location = Column(String(200), nullable=True)
    extra_data = Column(JSON, nullable=True)
    workflow_position = Column(Float, default=0)
    version = Column(Integer, default=1)
    transaction_id = Column(String(50), nullable=True, index=True)
    
    __table_args__ = (
        Index('idx_ledger_bo', 'buyer_order_id', 'activity_type'),
        Index('idx_ledger_fg', 'fg_key', 'activity_type'),
        Index('idx_ledger_transaction', 'transaction_id'),
        # T22: expression indexes on JSONB fields for scoped lookups.
        Index('idx_ledger_bo_version', 'buyer_order_id', 'version'),
        Index('idx_ledger_bo_type_status', 'buyer_order_id', 'activity_type', 'status'),
        Index('idx_ledger_po_token', text("(extra_data->>'poToken')")),
        Index('idx_ledger_req_key', text("(extra_data->>'requirementKey')")),
    )

# ==============================================================
# MODULE 6: RM ORDERS (Purchase Orders)
# ==============================================================
class RMOrder(Base):
    __tablename__ = "rm_orders"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    po_token = Column(String(50), nullable=False, index=True)
    buyer_order_ids = Column(Text, nullable=True)  # Comma-separated
    supplier = Column(String(200), nullable=False)
    supplier_alias = Column(String(200), nullable=True)
    po_date = Column(DateTime, server_default=func.now())
    status = Column(String(30), default="DRAFT")
    total_items = Column(Integer, default=0)
    total_qty = Column(Numeric(15, 4), default=0)
    total_amount = Column(Numeric(15, 4), default=0)
    po_type = Column(String(20), default="REGULAR")  # REGULAR, SHORTFALL
    original_po_token = Column(String(50), nullable=True)
    shortfall_note = Column(Text, nullable=True)
    created_date = Column(DateTime, server_default=func.now())
    updated_date = Column(DateTime, onupdate=func.now())
    extra_data = Column(JSON, nullable=True)
    created_by = Column(String(100), nullable=True)
    
    __table_args__ = (
        UniqueConstraint('business_id', 'po_token', name='uq_rm_business_po_token'),
        Index('idx_rm_po_token', 'po_token'),
        Index('idx_rm_supplier', 'supplier'),
        Index('idx_rm_status', 'status'),
        Index('idx_rm_type', 'po_type'),
        Index('idx_rm_original_po', 'original_po_token'),
    )

# ==============================================================
# MODULE 7: INSPECTION RECORDS (RM & FG)
# ==============================================================
class InspectionRecord(Base):
    __tablename__ = "inspection_records"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    inspection_id = Column(String(50), nullable=False, unique=True, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    reference = Column(String(100), nullable=True)  # PO Token or FG Key
    inspection_type = Column(String(30), nullable=False)  # RAW_MATERIAL, FINISHED_GOODS
    date = Column(DateTime, server_default=func.now())
    inspector = Column(String(100), nullable=True)
    item = Column(String(200), nullable=False)
    quantity = Column(Numeric(15, 4), default=0)
    sample_size = Column(Numeric(15, 4), default=0)
    defects = Column(Numeric(15, 4), default=0)
    defect_type = Column(String(100), nullable=True)
    quantity_passed = Column(Numeric(15, 4), default=0)
    quantity_rejected = Column(Numeric(15, 4), default=0)
    status = Column(String(30), default="PENDING")  # PENDING, PASSED, REJECTED
    remarks = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
    created_by = Column(String(100), nullable=True)
    
    __table_args__ = (
        Index('idx_insp_bo', 'buyer_order_id'),
        Index('idx_insp_type', 'inspection_type'),
        Index('idx_insp_status', 'status'),
        Index('idx_insp_reference', 'reference'),
    )

# ==============================================================
# MODULE 8: INVENTORY SNAPSHOT (Materialized View)
# ==============================================================
class InternalFGOrder(Base):
    __tablename__ = "internal_fg_orders"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    internal_order_id = Column(String(50), nullable=False, unique=True, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    unit_number = Column(Integer, default=1)
    quantity = Column(Numeric(15, 4), default=0)
    size = Column(String(20), nullable=True)  # per-size (Option A)
    production_status = Column(String(30), default="PENDING")  # PENDING, IN_PROGRESS, COMPLETED
    worker_assigned = Column(String(100), nullable=True)
    line_assigned = Column(String(100), nullable=True)
    location = Column(String(200), nullable=True)
    extra_data = Column(JSON, nullable=True)
    created_date = Column(DateTime, server_default=func.now())
    updated_date = Column(DateTime, onupdate=func.now())
    parent_order = Column(String(50), nullable=True)
    created_by = Column(String(100), nullable=True)
    
    __table_args__ = (
        Index('idx_ifg_bo', 'buyer_order_id'),
        Index('idx_ifg_fg', 'fg_key'),
        Index('idx_ifg_status', 'production_status'),
    )

# ==============================================================
# MODULE 10: FG INVENTORY (Finished Goods)
# ==============================================================
class CostingApproval(Base):
    __tablename__ = "costing_approvals"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    approval_status = Column(String(30), default="PENDING")  # PENDING, APPROVED, REJECTED
    approved_by = Column(String(100), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    locked_rates = Column(JSON, nullable=True)
    bom_version = Column(Integer, default=1)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
    
    __table_args__ = (
        Index('idx_ca_buyer_order', 'buyer_order_id'),
        Index('idx_ca_status', 'approval_status'),
    )

# ==============================================================
# MODULE 15: SHORTFALL TRACKING
# ==============================================================
class ShortfallTracking(Base):
    __tablename__ = "shortfall_tracking"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    po_token = Column(String(50), nullable=False, index=True)
    requirement_key = Column(String(200), nullable=False, index=True)
    shortfall_quantity = Column(Numeric(15, 4), default=0)
    original_ordered = Column(Numeric(15, 4), default=0)
    received_quantity = Column(Numeric(15, 4), default=0)
    shortfall_status = Column(String(30), default="PENDING")  # PENDING, REORDERED, CANCELLED
    reorder_po_token = Column(String(50), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    resolved_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    
    __table_args__ = (
        Index('idx_st_buyer_order', 'buyer_order_id'),
        Index('idx_st_po_token', 'po_token'),
        Index('idx_st_status', 'shortfall_status'),
        Index('idx_st_requirement', 'requirement_key'),
    )

# ==============================================================
# MODULE 16: STAGE TRANSITIONS (Audit Trail)
# ==============================================================
class FGInspectionRecord(Base):
    __tablename__ = "fg_inspection_records"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    inspection_id = Column(String(50), nullable=False, unique=True, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    size = Column(String(20), nullable=True)  # per-size (Option A)
    order_qty = Column(Numeric(15, 4), default=0)
    presented_qty = Column(Numeric(15, 4), default=0)
    inspected_qty = Column(Numeric(15, 4), default=0)
    minor_defects = Column(Integer, default=0)
    major_defects = Column(Integer, default=0)
    critical_defects = Column(Integer, default=0)
    status = Column(String(30), nullable=False, index=True)  # PASSED, FAILED
    inspector = Column(String(100), nullable=True)
    inspection_date = Column(DateTime, server_default=func.now())
    remarks = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    
    __table_args__ = (
        Index('idx_fginsp_bo', 'buyer_order_id'),
        Index('idx_fginsp_fg', 'fg_key'),
        Index('idx_fginsp_status', 'status'),
    )

# ==============================================================
# MODULE 18: DISPATCH RECORDS (FG outward dispatch)
# ==============================================================
class DispatchRecord(Base):
    __tablename__ = "dispatch_records"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    dispatch_id = Column(String(50), nullable=False, unique=True, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    buyer_order_no = Column(String(100), nullable=True)
    buyer_name = Column(String(200), nullable=True)
    invoice_no = Column(String(100), nullable=True)
    challan_no = Column(String(100), nullable=True)
    fg_key = Column(String(100), nullable=False, index=True)
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    size = Column(String(20), nullable=True)  # per-size dispatch (Option A)
    fg_qty = Column(Numeric(15, 4), default=0)
    dispatch_qty = Column(Numeric(15, 4), default=0)
    dispatched_by = Column(String(100), nullable=True)
    dispatched_at = Column(DateTime, server_default=func.now())
    remarks = Column(Text, nullable=True)
    
    __table_args__ = (
        Index('idx_disp_bo', 'buyer_order_id'),
        Index('idx_disp_fg', 'fg_key'),
        Index('idx_disp_invoice', 'invoice_no'),
    )

# ==============================================================
# MODULE 19: SEQUENCE COUNTERS (concurrency-safe ID generation)
# ==============================================================
