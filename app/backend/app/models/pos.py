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
    erpnext_credit_note = Column(String(140), nullable=True)
    invoice_number = Column(String(80), nullable=True, index=True)
    channel = Column(String(20), default="STORE")  # STORE | BOPIS | ONLINE
    customer_name = Column(String(200), nullable=True)
    customer_phone = Column(String(30), nullable=True)
    customer_gstin = Column(String(50), nullable=True)
    customer_state = Column(String(50), nullable=True)
    taxable_value = Column(Numeric(12, 2), default=0)
    discount_total = Column(Numeric(12, 2), default=0)
    cgst_total = Column(Numeric(12, 2), default=0)
    sgst_total = Column(Numeric(12, 2), default=0)
    igst_total = Column(Numeric(12, 2), default=0)
    round_off = Column(Numeric(6, 2), default=0)
    grand_total = Column(Numeric(12, 2), default=0)
    tenders_json = Column(Text, nullable=True)
    loyalty_points_earned = Column(Integer, default=0)
    einvoice_irn = Column(String(120), nullable=True)
    einvoice_qr = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class POSOrderLine(Base):
    __tablename__ = "pos_order_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    pos_order_id = Column(Integer, ForeignKey("pos_orders.id"), nullable=False)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False)
    master_fg_id = Column(String(50), nullable=True)
    unit_price = Column(Numeric(10, 2), nullable=False)
    qty = Column(Integer, default=1)
    hsn_code = Column(String(20), nullable=True)
    tax_rate = Column(Numeric(5, 2), default=0)
    cgst_amount = Column(Numeric(10, 2), default=0)
    sgst_amount = Column(Numeric(10, 2), default=0)
    igst_amount = Column(Numeric(10, 2), default=0)
    discount_pct = Column(Numeric(5, 2), default=0)
    discount_amount = Column(Numeric(10, 2), default=0)
    line_taxable = Column(Numeric(12, 2), default=0)
    line_total = Column(Numeric(12, 2), default=0)
    fg_code = Column(String(100), nullable=True)
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    size = Column(String(20), nullable=True)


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

class POSPromotion(Base):
    __tablename__ = "pos_promotions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    name = Column(String(200), nullable=False)
    rule_type = Column(String(30), nullable=False)  # PERCENT | FLAT | CATEGORY_PCT | COUPON | BOGO
    value = Column(Numeric(10, 2), default=0)
    category_or_sku = Column(String(150), nullable=True)
    coupon_code = Column(String(50), nullable=True, index=True)
    min_bill = Column(Numeric(10, 2), default=0)
    active_from = Column(DateTime, nullable=True)
    active_to = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())


class POSGiftVoucher(Base):
    __tablename__ = "pos_gift_vouchers"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    code = Column(String(60), unique=True, nullable=False, index=True)
    initial_amount = Column(Numeric(12, 2), default=0)
    balance_amount = Column(Numeric(12, 2), default=0)
    status = Column(String(20), default="ACTIVE")  # ACTIVE | REDEEMED | EXPIRED | VOID
    issued_at = Column(DateTime, server_default=func.now())
    expires_at = Column(DateTime, nullable=True)
    redeemed_order_id = Column(Integer, nullable=True)


class POSBopisReservation(Base):
    __tablename__ = "pos_bopis_reservations"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False)
    status = Column(String(20), default="RESERVED")  # RESERVED | FULFILLED | CANCELLED
    customer_name = Column(String(200), nullable=True)
    customer_phone = Column(String(30), nullable=True)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
