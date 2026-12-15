from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Text, ForeignKey, func, Numeric
from sqlalchemy.sql import func
from ..db.database import Base


class StockTransfer(Base):
    __tablename__ = "stock_transfers"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False)
    from_store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    to_store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    status = Column(String(20), default="IN_TRANSIT")  # IN_TRANSIT | COMPLETED | CANCELLED
    scanned_out_at = Column(DateTime, server_default=func.now())
    scanned_out_by = Column(Integer, nullable=True)
    scanned_in_at = Column(DateTime, nullable=True)
    scanned_in_by = Column(Integer, nullable=True)


class POSSession(Base):
    __tablename__ = "pos_sessions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    cashier_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    opened_at = Column(DateTime, server_default=func.now())
    closed_at = Column(DateTime, nullable=True)
    opening_cash = Column(Numeric(10, 2), default=0)
    closing_cash = Column(Numeric(10, 2), nullable=True)
    status = Column(String(20), default="OPEN")  # OPEN | CLOSED


class POSOrder(Base):
    __tablename__ = "pos_orders"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("pos_sessions.id"), nullable=True)
    cashier_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    offline_id = Column(String(64), unique=True, nullable=True)
    total_amount = Column(Numeric(12, 2), nullable=False, default=0)
    paid_amount = Column(Numeric(12, 2), nullable=False, default=0)
    payment_method = Column(String(20), default="CASH")  # CASH | CARD | UPI | SPLIT | CREDIT
    status = Column(String(20), default="PAID")  # PAID | VOID | REFUNDED
    erpnext_invoice = Column(String(140), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class POSOrderLine(Base):
    __tablename__ = "pos_order_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    pos_order_id = Column(Integer, ForeignKey("pos_orders.id"), nullable=False)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False)
    master_fg_id = Column(String(50), nullable=True)
    unit_price = Column(Numeric(10, 2), nullable=False)
    qty = Column(Integer, default=1)


class FGPurchaseOrder(Base):
    __tablename__ = "fg_purchase_orders"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    po_number = Column(String(64), nullable=False)
    vendor_id = Column(String(50), ForeignKey("master_data.id"), nullable=False)
    status = Column(String(20), default="OPEN")  # OPEN | PARTIAL | RECEIVED
    total_qty = Column(Integer, default=0)
    received_qty = Column(Integer, default=0)
    erpnext_po = Column(String(140), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class FGPurchaseLine(Base):
    __tablename__ = "fg_purchase_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    po_id = Column(Integer, ForeignKey("fg_purchase_orders.id"), nullable=False)
    master_fg_id = Column(String(50), nullable=False)
    qty = Column(Integer, nullable=False)
    rate = Column(Numeric(10, 2), nullable=False, default=0)
    received_qty = Column(Integer, default=0)
