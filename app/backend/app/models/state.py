from sqlalchemy import text, Column, Integer, String, Float, DateTime, JSON, Text, Boolean, ForeignKey, Index, Numeric, func, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from ..db.database import Base
import uuid

class InventorySnapshot(Base):
    __tablename__ = "inventory_snapshot"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    requirement_key = Column(String(200), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    item_no = Column(String(50), nullable=True)
    item_name = Column(String(200), nullable=True)
    garment_size = Column(String(20), nullable=True)
    color = Column(String(50), nullable=True)
    supplier = Column(String(200), nullable=True)
    location = Column(String(200), nullable=True)
    extra_data = Column(JSON, nullable=True)
    total_required_qty = Column(Numeric(15, 4), default=0)
    total_grn_received_qty = Column(Numeric(15, 4), default=0)
    total_issued_qty = Column(Numeric(15, 4), default=0)
    current_stock = Column(Numeric(15, 4), default=0)
    pending_shortfall = Column(Numeric(15, 4), default=0)
    last_updated = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    __table_args__ = (
        UniqueConstraint('business_id', 'requirement_key', name='uq_snap_business_req'),
        Index('idx_snapshot_bo', 'buyer_order_id'),
        Index('idx_snapshot_fg', 'fg_key'),
        Index('idx_snapshot_item', 'item_no'),
        Index('idx_snapshot_req', 'requirement_key'),
        # T22: per-order / per-FG aggregation.
        Index('idx_snapshot_bo_fg', 'buyer_order_id', 'fg_key'),
    )

# ==============================================================
# MODULE 9: INTERNAL FG ORDERS (Unit-wise Production)
# ==============================================================
class FGInventory(Base):
    __tablename__ = "fg_inventory"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    fg_key = Column(String(100), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    garment_size = Column(String(20), nullable=True)
    quantity_produced = Column(Numeric(15, 4), default=0)
    quantity_inspected = Column(Numeric(15, 4), default=0)
    quantity_passed = Column(Numeric(15, 4), default=0)
    quantity_rejected = Column(Numeric(15, 4), default=0)
    quantity_ready = Column(Numeric(15, 4), default=0)
    location = Column(String(200), nullable=True)
    extra_data = Column(JSON, nullable=True)
    status = Column(String(30), default="PRODUCED")  # PRODUCED, INSPECTED, READY, DISPATCHED
    batch_id = Column(String(50), nullable=True)
    production_date = Column(DateTime, nullable=True)
    last_updated = Column(DateTime, server_default=func.now(), onupdate=func.now())
    
    __table_args__ = (
        Index('idx_fginv_fg', 'fg_key'),
        Index('idx_fginv_bo', 'buyer_order_id'),
        Index('idx_fginv_status', 'status'),
    )

# ==============================================================
# MODULE 11: WORKFLOW STATE (Token Tracking)
# ==============================================================
class WorkflowState(Base):
    __tablename__ = "workflow_state"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    token_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    current_stage = Column(String(50), nullable=False)
    previous_stage = Column(String(50), nullable=True)
    status = Column(String(30), default="ACTIVE")
    processed_at = Column(DateTime, server_default=func.now())
    processed_by = Column(String(100), nullable=True)
    last_action = Column(String(50), nullable=True)
    
    __table_args__ = (
        Index('idx_ws_token', 'token_id'),
        Index('idx_ws_bo', 'buyer_order_id'),
        Index('idx_ws_stage', 'current_stage'),
    )

# ==============================================================
# MODULE 12: SYSTEM SETTINGS
# ==============================================================
class StageTransition(Base):
    __tablename__ = "stage_transitions"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    from_stage = Column(String(50), nullable=False, index=True)
    to_stage = Column(String(50), nullable=False, index=True)
    transition_type = Column(String(30), nullable=False, index=True)  # PROCESS, CANCEL, APPROVE, REJECT
    triggered_by = Column(String(100), nullable=True)
    triggered_at = Column(DateTime, server_default=func.now())
    notes = Column(Text, nullable=True)
    transition_metadata = Column(JSON, nullable=True)
    
    __table_args__ = (
        Index('idx_stage_bo', 'buyer_order_id'),
        Index('idx_stage_from', 'from_stage'),
        Index('idx_stage_to', 'to_stage'),
        Index('idx_stage_type', 'transition_type'),
    )

# ==============================================================
# WORKFLOW TOKEN - Stage + Version + Locking
# ==============================================================
class WorkflowToken(Base):
    __tablename__ = "workflow_tokens"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=False, index=True)
    current_stage = Column(String(50), nullable=False)
    current_version = Column(Integer, default=1)
    status = Column(String(30), default="ACTIVE")  # ACTIVE, CANCELLED, CLOSED
    locked_by = Column(String(100), nullable=True)
    locked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
    
    __table_args__ = (
        UniqueConstraint('business_id', 'buyer_order_id', name='uq_wf_business_order_id'),
        Index('idx_wf_token_bo', 'buyer_order_id'),
        Index('idx_wf_stage', 'current_stage'),
        Index('idx_wf_status', 'status'),
    )

# ==============================================================
# MODULE 17: FG INSPECTION RECORDS (AQL-based garment inspection)
# ==============================================================
