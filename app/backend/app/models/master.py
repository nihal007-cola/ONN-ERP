from sqlalchemy import text, Column, Integer, String, Float, DateTime, JSON, Text, Boolean, ForeignKey, Index, Numeric, func, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from ..db.database import Base
import uuid

class MasterData(Base):
    __tablename__ = "master_data"
    
    id = Column(String(50), primary_key=True, default=lambda: f"PARTY-{uuid.uuid4().hex[:6].upper()}")
    business_id = Column(String(50), nullable=False, index=True)
    category = Column(String(20), nullable=False)  # BUYER, SUPPLIER
    name = Column(String(200), nullable=False)
    gst_no = Column(String(50), nullable=True)
    address = Column(Text, nullable=True)
    state = Column(String(50), nullable=True)  # buyer/supplier state (GST place-of-supply / inter-state)
    price_list_id = Column(Integer, ForeignKey("price_lists.id"), nullable=True)  # party's assigned price list (Ginesys)
    contact_person = Column(String(100), nullable=True)
    contact_no = Column(String(50), nullable=True)
    email = Column(String(100), nullable=True)
    payment_term = Column(String(100), nullable=True)
    added_date = Column(DateTime, server_default=func.now())
    status = Column(String(20), default="ACTIVE")  # ACTIVE, INACTIVE
    created_by = Column(String(100), nullable=True)
    updated_at = Column(DateTime, onupdate=func.now())
    
    __table_args__ = (
        UniqueConstraint('business_id', 'name', name='uq_master_business_name'),
        Index('idx_master_category', 'category'),
        Index('idx_master_name', 'name'),
        Index('idx_master_status', 'status'),
    )

# ==============================================================
# MODULE 2: MASTER INVENTORY - RM Items with Versioning
# ==============================================================
class MasterInventory(Base):
    __tablename__ = "master_inventory"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    item_no = Column(String(50), nullable=False)
    item_name = Column(String(200), nullable=False)
    category = Column(String(20), default="RM")  # RM, FG
    uom = Column(String(20), nullable=False)  # PCS, MTR, KG, CONE
    hsn = Column(String(20), nullable=True)
    standard_rate = Column(Numeric(15, 4), default=0)
    cgst = Column(Numeric(10, 4), default=0)
    sgst = Column(Numeric(10, 4), default=0)
    igst = Column(Numeric(10, 4), default=0)
    preferred_supplier = Column(String(200), nullable=True)
    lead_time = Column(Integer, default=0)
    min_stock = Column(Numeric(15, 4), default=0)
    max_stock = Column(Numeric(15, 4), default=0)
    location = Column(String(200), nullable=True)
    extra_data = Column(JSON, nullable=True)
    status = Column(String(20), default="ACTIVE")  # ACTIVE, INACTIVE, OBSOLETE, REPLACED
    version = Column(Integer, default=1)
    version_of = Column(String(50), nullable=True)
    changed_at = Column(DateTime, nullable=True)
    changed_by = Column(String(100), nullable=True)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    
    __table_args__ = (
        UniqueConstraint('business_id', 'item_no', name='uq_inv_business_item_no'),
        Index('idx_inv_item_no', 'item_no'),
        Index('idx_inv_name', 'item_name'),
        Index('idx_inv_category', 'category'),
        Index('idx_inv_status', 'status'),
        Index('idx_inv_version_of', 'version_of'),
    )

# ==============================================================
# MODULE 3: MASTER FG - BOM Templates
# ==============================================================
class MasterFG(Base):
    __tablename__ = "master_fg"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    fg_code = Column(String(100), nullable=False)
    design_name = Column(String(200), nullable=False)
    color = Column(String(50), nullable=False)
    size = Column(String(20), nullable=True, default="FREE")
    retail_price = Column(Numeric(10, 2), nullable=True)  # per design+colour; gate for transfer/dispatch
    status = Column(String(20), default="DRAFT")  # DRAFT, ACTIVE, OBSOLETE, REPLACED
    created_date = Column(DateTime, server_default=func.now())
    last_used = Column(DateTime, nullable=True)
    version = Column(Integer, default=1)
    version_of = Column(String(100), nullable=True)
    bom_items = Column(JSON, nullable=True)  # List of BOM items
    created_by = Column(String(100), nullable=True)
    updated_at = Column(DateTime, onupdate=func.now())
    
    __table_args__ = (
        UniqueConstraint('business_id', 'fg_code', name='uq_fg_business_code'),
        Index('idx_fg_design', 'design_name'),
        Index('idx_fg_color', 'color'),
        Index('idx_fg_status', 'status'),
    )

# ==============================================================
# MODULE 4: BUYER ORDERS
# ==============================================================
class SequenceCounter(Base):
    __tablename__ = "sequence_counters"

    business_id = Column(String(50), primary_key=True)
    name = Column(String(50), primary_key=True)
    value = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

# ==============================================================
# MODULE 20: PASSWORD RESET OTPs
# ==============================================================

# ==============================================================
# MODULE 23: STORES (Retail, Godown, POS)
# ==============================================================
class Store(Base):
    __tablename__ = "stores"
    id = Column(String(50), primary_key=True) # e.g., "ST-KOL-01"
    business_id = Column(String(50), index=True, nullable=False)
    name = Column(String(200), nullable=False)
    type = Column(String(20), nullable=False, default="RETAIL") # WAREHOUSE, GODOWN, RETAIL
    address = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    erpnext_warehouse = Column(String(140), nullable=True)
    state = Column(String(50), nullable=True, default="West Bengal")
    gstin = Column(String(50), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

# ==============================================================
# MODULE 24: FG UNITS (Barcodes)
# ==============================================================
class FGUnit(Base):
    __tablename__ = "fg_units"
    id = Column(Integer, primary_key=True, autoincrement=True)
    barcode_id = Column(String(64), unique=True, index=True, nullable=False) # ONN-1-000317
    scan_token = Column(String(64), unique=True, index=True, nullable=False) # 7f3a9c2e
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=True) # NULL until transferred to store
    master_fg_id = Column(String(50), ForeignKey("master_fg.id"), nullable=False)
    
    source = Column(String(20), nullable=False) # PRODUCTION or PURCHASE
    buyer_order_id = Column(String(50), nullable=True) # if PRODUCTION
    status = Column(String(20), default="IN_STOCK") # IN_STOCK, IN_TRANSIT, SOLD, RETURNED
    size = Column(String(20), nullable=True)  # per-piece size (Option A)
    bin_location = Column(String(100), nullable=True)  # optional rack/bin at inward
    minted_at = Column(DateTime, server_default=func.now())

# ==============================================================
# PRICING — GINESYS PRICE LIST MODEL (Phase 1)
# ==============================================================
class PriceList(Base):
    __tablename__ = "price_lists"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    price_type = Column(String(20), nullable=False, default="RSP")  # RSP | WSP | MRP | STANDARD | EFFECTIVE | FIFO
    factor_pct = Column(Numeric(10, 2), nullable=True)  # markup/markdown on base
    include_tax = Column(Boolean, default=False)
    round_off = Column(String(20), nullable=True, default="ROUND")  # UPPER | LOWER | ROUND
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    __table_args__ = (
        UniqueConstraint('business_id', 'name', name='uq_pricelist_business_name'),
        Index('idx_pricelist_type', 'price_type'),
    )

class PriceListItem(Base):
    __tablename__ = "price_list_items"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    price_list_id = Column(Integer, ForeignKey("price_lists.id"), nullable=False, index=True)
    master_fg_id = Column(Integer, ForeignKey("master_fg.id"), nullable=False, index=True)
    rate = Column(Numeric(12, 2), nullable=False, default=0)
    fixed_price = Column(Boolean, default=False)
    effective_from = Column(DateTime, nullable=True)
    effective_to = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    __table_args__ = (
        UniqueConstraint('price_list_id', 'master_fg_id', name='uq_pli_list_fg'),
        Index('idx_pli_fg', 'master_fg_id'),
    )

class StorePriceOverride(Base):
    __tablename__ = "store_price_overrides"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False, index=True)
    master_fg_id = Column(Integer, ForeignKey("master_fg.id"), nullable=False, index=True)
    rate = Column(Numeric(12, 2), nullable=False, default=0)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    __table_args__ = (
        UniqueConstraint('store_id', 'master_fg_id', name='uq_spo_store_fg'),
    )

# ==============================================================
# DOCUMENT NUMBERING SCHEME (Phase 2)
# ==============================================================
class DocumentNumbering(Base):
    __tablename__ = "document_numbering"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    doc_type = Column(String(20), nullable=False, index=True)  # INVOICE | CHALLAN | GRN | PO | CN
    basis = Column(String(20), nullable=False, default="SITE")  # SITE | ORG | ORG_GROUP
    site_id = Column(String(50), nullable=True)  # store/site id when basis=SITE
    prefix = Column(String(50), nullable=True, default="")
    suffix = Column(String(50), nullable=True, default="")
    auto_length = Column(Integer, nullable=False, default=4)
    next_seq = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    __table_args__ = (
        UniqueConstraint('business_id', 'doc_type', 'site_id', name='uq_docnum_biz_type_site'),
        Index('idx_docnum_type', 'doc_type'),
    )
