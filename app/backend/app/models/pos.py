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
    cash_difference_reason = Column(Text, nullable=True)


class FGDispatchChallan(Base):
    __tablename__ = "fg_dispatch_challans"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    challan_no = Column(String(60), nullable=False, index=True)
    buyer_order_id = Column(String(50), nullable=True, index=True)
    buyer_order_no = Column(String(100), nullable=True)
    buyer_party_id = Column(String(50), nullable=True)
    buyer_name = Column(String(200), nullable=True)
    buyer_gstin = Column(String(50), nullable=True)
    buyer_state = Column(String(50), nullable=True)
    place_of_supply = Column(String(50), nullable=True)
    is_interstate = Column(Boolean, default=False)
    status = Column(String(20), default="OPEN")  # OPEN | INVOICED | CANCELLED
    invoice_no = Column(String(60), nullable=True)
    price_list_id = Column(Integer, nullable=True)
    taxable_value = Column(Numeric(12, 2), default=0)
    discount_total = Column(Numeric(12, 2), default=0)
    cgst_total = Column(Numeric(12, 2), default=0)
    sgst_total = Column(Numeric(12, 2), default=0)
    igst_total = Column(Numeric(12, 2), default=0)
    round_off = Column(Numeric(6, 2), default=0)
    grand_total = Column(Numeric(12, 2), default=0)
    erpnext_invoice = Column(String(140), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    invoiced_at = Column(DateTime, nullable=True)


class FGDispatchChallanLine(Base):
    __tablename__ = "fg_dispatch_challan_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    challan_id = Column(Integer, ForeignKey("fg_dispatch_challans.id"), nullable=False, index=True)
    master_fg_id = Column(String(50), nullable=True)
    fg_code = Column(String(100), nullable=True)
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    size = Column(String(20), nullable=True)
    qty = Column(Integer, default=0)
    unit_price = Column(Numeric(10, 2), default=0)
    hsn_code = Column(String(20), nullable=True)
    tax_rate = Column(Numeric(5, 2), default=0)
    line_taxable = Column(Numeric(12, 2), default=0)
    cgst_amount = Column(Numeric(10, 2), default=0)
    sgst_amount = Column(Numeric(10, 2), default=0)
    igst_amount = Column(Numeric(10, 2), default=0)
    line_total = Column(Numeric(12, 2), default=0)
    barcodes_json = Column(Text, nullable=True)  # auto-picked fg_units barcodes


class MarketplaceOrder(Base):
    __tablename__ = "marketplace_orders"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    channel = Column(String(20), nullable=False)  # AMAZON | FLIPKART | MYNTRA | SHOPIFY | OTHER
    external_order_id = Column(String(120), nullable=False, index=True)
    external_order_date = Column(DateTime, nullable=True)
    buyer_name = Column(String(200), nullable=True)
    buyer_phone = Column(String(30), nullable=True)
    buyer_email = Column(String(200), nullable=True)
    shipping_address = Column(Text, nullable=True)
    buyer_state = Column(String(50), nullable=True)
    buyer_gstin = Column(String(50), nullable=True)
    total_amount = Column(Numeric(12, 2), default=0)
    status = Column(String(20), default="NEW")  # NEW | CONFIRMED | ALLOCATED | PICKED | PACKED | SHIPPED | DELIVERED | CANCELLED | RETURNED | RTO
    raw_payload = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    processed_at = Column(DateTime, nullable=True)
    # OMS-1/4/5 — order-level code + document/courier fields
    order_barcode = Column(String(120), nullable=True)   # order-level scannable ref
    order_qr = Column(String(255), nullable=True)         # order-level QR payload / value
    channel_charges = Column(Numeric(12, 2), default=0)   # marketplace fees/charges
    payment_status = Column(String(20), default="PENDING")  # PENDING | PAID | SETTLED | REFUNDED
    awb = Column(String(80), nullable=True)               # courier AWB / tracking number
    courier_name = Column(String(80), nullable=True)
    allocated_store_id = Column(String(50), nullable=True)  # fulfilling store/godown


class MarketplaceOrderLine(Base):
    __tablename__ = "marketplace_order_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("marketplace_orders.id"), nullable=False, index=True)
    sku = Column(String(100), nullable=True)       # fg_code
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    size = Column(String(20), nullable=True)
    qty = Column(Integer, default=1)
    unit_price = Column(Numeric(10, 2), default=0)
    line_total = Column(Numeric(12, 2), default=0)


class ShipRequest(Base):
    __tablename__ = "ship_requests"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)  # fulfilling store
    channel = Column(String(20), default="ONLINE")  # ONLINE | MARKETPLACE | BOPIS_SHIP
    external_order_ref = Column(String(120), nullable=True)
    customer_name = Column(String(200), nullable=True)
    customer_phone = Column(String(30), nullable=True)
    customer_gstin = Column(String(50), nullable=True)
    customer_state = Column(String(50), nullable=True)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=True)
    status = Column(String(20), default="OPEN")  # OPEN | RESERVED | SHIPPED | CANCELLED
    pos_order_id = Column(Integer, ForeignKey("pos_orders.id"), nullable=True)
    carrier = Column(String(120), nullable=True)
    tracking_no = Column(String(120), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    shipped_at = Column(DateTime, nullable=True)


class OMSSettlement(Base):
    __tablename__ = "oms_settlements"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    order_id = Column(Integer, nullable=True, index=True)
    channel = Column(String(30), nullable=True)
    external_order_id = Column(String(120), nullable=True)
    gross_amount = Column(Numeric(12, 2), default=0)
    commission = Column(Numeric(12, 2), default=0)
    shipping_fee = Column(Numeric(12, 2), default=0)
    other_deductions = Column(Numeric(12, 2), default=0)
    net_payout = Column(Numeric(12, 2), default=0)
    payout_ref = Column(String(120), nullable=True)
    payout_date = Column(DateTime, nullable=True)
    reconciled = Column(Boolean, default=False)
    variance = Column(Numeric(12, 2), default=0)
    created_at = Column(DateTime, server_default=func.now())


class OMSChannelConnector(Base):
    __tablename__ = "oms_channel_connectors"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    channel = Column(String(30), nullable=False)          # SHOPIFY | FLIPKART | AMAZON | MYNTRA | ...
    display_name = Column(String(120), nullable=True)
    credentials_json = Column(Text, nullable=True)         # per-tenant creds (never committed)
    is_active = Column(Boolean, default=False)
    cursor = Column(String(80), nullable=True)             # last synced marker (order id/time)
    last_sync_at = Column(DateTime, nullable=True)
    last_sync_status = Column(String(20), nullable=True)   # OK | FAILED | NOT_CONFIGURED
    last_sync_count = Column(Integer, default=0)
    created_at = Column(DateTime, server_default=func.now())


class OMSConnectorSyncLog(Base):
    __tablename__ = "oms_connector_sync_log"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    channel = Column(String(30), nullable=False)
    started_at = Column(DateTime, server_default=func.now())
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(20), default="RUNNING")   # OK | FAILED | NOT_CONFIGURED
    fetched = Column(Integer, default=0)
    created = Column(Integer, default=0)
    skipped = Column(Integer, default=0)
    error = Column(Text, nullable=True)


class OMSCourier(Base):
    __tablename__ = "oms_couriers"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    courier_code = Column(String(40), nullable=False)     # SHIPROCKET | DELHIVERY | BLUEDART | FEDEX | MANUAL
    display_name = Column(String(120), nullable=True)
    credentials_json = Column(Text, nullable=True)         # API creds (never committed in git)
    is_active = Column(Boolean, default=False)             # becomes True once creds set + test passes
    auto_awb = Column(Boolean, default=False)              # auto-generate AWB via API (else manual)
    last_test_at = Column(DateTime, nullable=True)
    last_test_status = Column(String(20), nullable=True)   # OK | FAILED | NOT_CONFIGURED
    created_at = Column(DateTime, server_default=func.now())


class OMSRoutingRule(Base):
    __tablename__ = "oms_routing_rules"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    name = Column(String(120), nullable=False)
    priority = Column(Integer, default=100)           # lower = higher priority
    channel = Column(String(20), nullable=True)       # NULL = all channels
    pincode_prefix = Column(String(20), nullable=True)  # NULL = any
    state = Column(String(50), nullable=True)         # NULL = any
    prefer_store_type = Column(String(20), nullable=True)  # RETAIL | WAREHOUSE | GODOWN | NULL
    prefer_store_id = Column(String(50), nullable=True)
    fallback_store_id = Column(String(50), nullable=True)
    allow_split = Column(Boolean, default=True)
    buffer_stock = Column(Integer, default=0)         # units kept as buffer
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())


class InventoryReservation(Base):
    __tablename__ = "inventory_reservations"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False, index=True)
    reference_type = Column(String(20), default="ORDER")  # ORDER | B2B_DISPATCH | TRANSFER
    reference_id = Column(String(120), nullable=True)
    status = Column(String(20), default="ACTIVE")  # ACTIVE | RELEASED | CONSUMED
    picked_at = Column(DateTime, nullable=True)
    reserved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    released_at = Column(DateTime, nullable=True)


class CycleCount(Base):
    __tablename__ = "cycle_counts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    bin_label = Column(String(100), nullable=True)  # NULL = whole store
    status = Column(String(20), default="OPEN")  # OPEN | SUBMITTED | CANCELLED
    expected_total = Column(Integer, default=0)
    counted_total = Column(Integer, default=0)
    variance_total = Column(Integer, default=0)
    counted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    submitted_at = Column(DateTime, nullable=True)


class CycleCountLine(Base):
    __tablename__ = "cycle_count_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    cycle_count_id = Column(Integer, ForeignKey("cycle_counts.id"), nullable=False, index=True)
    barcode = Column(String(64), nullable=False)
    expected = Column(Integer, default=1)  # system expects this unit present (1) or not (0)
    counted = Column(Integer, default=0)   # counted present (1) / not found (0)
    variance = Column(Integer, default=0)  # counted - expected


class BinLocation(Base):
    __tablename__ = "bin_locations"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False, index=True)
    rack_code = Column(String(40), nullable=False)
    bin_code = Column(String(40), nullable=True)
    label = Column(String(100), nullable=False)
    zone = Column(String(40), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())


class EWayBill(Base):
    __tablename__ = "eway_bills"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    pos_order_id = Column(Integer, ForeignKey("pos_orders.id"), nullable=True, index=True)
    dispatch_ref = Column(String(120), nullable=True)  # B2B dispatch reference (Phase 7)
    eway_number = Column(String(60), nullable=True)
    eway_date = Column(DateTime, server_default=func.now())
    valid_until = Column(DateTime, nullable=True)
    status = Column(String(20), default="GENERATED")  # GENERATED | CANCELLED | EXPIRED
    payload_json = Column(Text, nullable=True)
    generated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class POSHeldBill(Base):
    __tablename__ = "pos_held_bills"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("pos_sessions.id"), nullable=True)
    cashier_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    label = Column(String(120), nullable=True)  # optional name/tag for the held bill
    customer_name = Column(String(200), nullable=True)
    customer_phone = Column(String(30), nullable=True)
    customer_gstin = Column(String(50), nullable=True)
    customer_state = Column(String(50), nullable=True)
    lines_json = Column(Text, nullable=False)  # JSON array of cart lines
    bill_discount = Column(Numeric(10, 2), default=0)
    bill_discount_type = Column(String(10), default="AMOUNT")
    coupon_code = Column(String(50), nullable=True)
    status = Column(String(20), default="HOLD")  # HOLD | RESUMED | CANCELLED
    created_at = Column(DateTime, server_default=func.now())
    resumed_at = Column(DateTime, nullable=True)


class POSCashDenomination(Base):
    __tablename__ = "pos_cash_denominations"
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("pos_sessions.id"), nullable=False, index=True)
    denomination = Column(Integer, nullable=False)
    qty = Column(Integer, nullable=False, default=0)
    amount = Column(Numeric(12, 2), default=0)
    created_at = Column(DateTime, server_default=func.now())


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
    einvoice_status = Column(String(20), nullable=True)      # STUB | GENERATED | CANCELLED | FAILED
    einvoice_ack_no = Column(String(60), nullable=True)
    einvoice_ack_date = Column(DateTime, nullable=True)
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
    rule_type = Column(String(30), nullable=False)  # PERCENT | FLAT | CATEGORY_PCT | COUPON | BOGO | BUY_X_GET_Y | SLAB
    value = Column(Numeric(10, 2), default=0)
    category_or_sku = Column(String(150), nullable=True)
    coupon_code = Column(String(50), nullable=True, index=True)
    min_bill = Column(Numeric(10, 2), default=0)
    active_from = Column(DateTime, nullable=True)
    active_to = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    # --- PO4.1: full Ginesys promotions engine fields ---
    buy_qty = Column(Integer, nullable=True)
    get_qty = Column(Integer, nullable=True)
    get_discount_pct = Column(Numeric(5, 2), default=100)
    get_item_scope = Column(String(20), nullable=True)  # SAME | CATEGORY | ANY
    slab_json = Column(Text, nullable=True)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=True)
    customer_segment = Column(String(30), nullable=True)  # WALK_IN | B2B | LOYALTY
    priority = Column(Integer, default=100)
    stackable = Column(Boolean, default=True)
    auto_apply = Column(Boolean, default=False)
    max_discount_amount = Column(Numeric(10, 2), nullable=True)
    usage_limit_total = Column(Integer, nullable=True)
    usage_limit_per_customer = Column(Integer, nullable=True)
    used_count = Column(Integer, default=0)


class POSPettyExpense(Base):
    __tablename__ = "pos_petty_expenses"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("pos_sessions.id"), nullable=True, index=True)
    expense_date = Column(DateTime, server_default=func.now())
    category = Column(String(60), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False, default=0)
    payment_method = Column(String(20), default="CASH")  # CASH | UPI | CARD
    paid_to = Column(String(200), nullable=True)
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class POSLayaway(Base):
    __tablename__ = "pos_layaways"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    customer_name = Column(String(200), nullable=False)
    customer_phone = Column(String(30), nullable=True)
    customer_gstin = Column(String(50), nullable=True)
    customer_state = Column(String(50), nullable=True)
    status = Column(String(20), default="ACTIVE")  # ACTIVE | COMPLETED | CANCELLED | EXPIRED
    total_amount = Column(Numeric(12, 2), default=0)
    paid_amount = Column(Numeric(12, 2), default=0)
    balance_amount = Column(Numeric(12, 2), default=0)
    expires_at = Column(DateTime, nullable=True)
    pos_order_id = Column(Integer, ForeignKey("pos_orders.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    completed_at = Column(DateTime, nullable=True)


class POSLayawayLine(Base):
    __tablename__ = "pos_layaway_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    layaway_id = Column(Integer, ForeignKey("pos_layaways.id"), nullable=False, index=True)
    barcode = Column(String(64), ForeignKey("fg_units.barcode_id"), nullable=False)
    master_fg_id = Column(String(50), nullable=True)
    unit_price = Column(Numeric(10, 2), nullable=False, default=0)
    qty = Column(Integer, default=1)
    fg_code = Column(String(100), nullable=True)
    design_name = Column(String(200), nullable=True)
    color = Column(String(50), nullable=True)
    size = Column(String(20), nullable=True)


class POSLayawayPayment(Base):
    __tablename__ = "pos_layaway_payments"
    id = Column(Integer, primary_key=True, autoincrement=True)
    layaway_id = Column(Integer, ForeignKey("pos_layaways.id"), nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    method = Column(String(20), default="CASH")  # CASH | CARD | UPI | WALLET | CREDIT
    ref = Column(String(120), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class POSDiscountApproval(Base):
    __tablename__ = "pos_discount_approvals"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), index=True, nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=False)
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    approver_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    barcode = Column(String(64), nullable=True)  # NULL = bill-level discount
    discount_type = Column(String(20), default="PCT")  # PCT | AMOUNT
    discount_value = Column(Numeric(10, 2), default=0)
    cart_hash = Column(String(64), nullable=False)
    reason = Column(String(200), nullable=True)
    status = Column(String(20), default="PENDING")  # PENDING | APPROVED | REJECTED | USED | EXPIRED
    otp_hash = Column(String(255), nullable=False)
    attempts = Column(Integer, default=0)
    expires_at = Column(DateTime, nullable=False)
    approved_at = Column(DateTime, nullable=True)
    used_at = Column(DateTime, nullable=True)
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
    # PO4.6 — third-party e-GV fields
    issuer_type = Column(String(20), default="IN_HOUSE")  # IN_HOUSE | THIRD_PARTY
    issuer_name = Column(String(100), nullable=True)
    recipient_name = Column(String(200), nullable=True)
    recipient_phone = Column(String(30), nullable=True)
    is_e_gv = Column(Boolean, default=False)
    approval_ref = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)


class POSGiftVoucherRedemption(Base):
    __tablename__ = "pos_gift_voucher_redemptions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    voucher_id = Column(Integer, ForeignKey("pos_gift_vouchers.id"), nullable=False, index=True)
    order_id = Column(Integer, nullable=True)
    amount = Column(Numeric(12, 2), default=0)
    store_id = Column(String(50), nullable=True)
    redeemed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    redeemed_at = Column(DateTime, server_default=func.now())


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

# ==============================================================
# PROCUREMENT — PURCHASE INDENT (Phase 3)
# ==============================================================
class PurchaseIndent(Base):
    __tablename__ = "purchase_indents"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    indent_no = Column(String(64), nullable=False, index=True)
    requested_by = Column(String(100), nullable=True)
    department = Column(String(100), nullable=True)
    status = Column(String(20), default="OPEN")  # OPEN | APPROVED | CONVERTED | CANCELLED
    notes = Column(Text, nullable=True)
    approved_by = Column(String(100), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    po_id = Column(Integer, nullable=True)  # converted PO id
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())


class PurchaseIndentLine(Base):
    __tablename__ = "purchase_indent_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    indent_id = Column(Integer, ForeignKey("purchase_indents.id"), nullable=False, index=True)
    master_fg_id = Column(String(50), nullable=True)
    item_code = Column(String(100), nullable=True)
    item_name = Column(String(200), nullable=True)
    qty = Column(Numeric(15, 4), default=0)
    rate_estimate = Column(Numeric(12, 2), default=0)
    remarks = Column(Text, nullable=True)

# ==============================================================
# PROCUREMENT — VENDOR RATE CONTRACTS (Phase 3)
# ==============================================================
class VendorRateContract(Base):
    __tablename__ = "vendor_rate_contracts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    vendor_id = Column(String(50), ForeignKey("master_data.id"), nullable=False, index=True)
    master_fg_id = Column(String(50), nullable=True, index=True)
    item_code = Column(String(100), nullable=True)
    rate = Column(Numeric(12, 2), nullable=False, default=0)
    valid_from = Column(DateTime, nullable=True)
    valid_to = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

# ==============================================================
# PROCUREMENT — LANDED COSTS (Phase 3)
# ==============================================================
class LandedCost(Base):
    __tablename__ = "landed_costs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    grn_ref = Column(String(64), nullable=True, index=True)   # GRN id / receipt ref
    po_id = Column(Integer, nullable=True, index=True)
    freight = Column(Numeric(12, 2), default=0)
    duty = Column(Numeric(12, 2), default=0)
    handling = Column(Numeric(12, 2), default=0)
    other_charges = Column(Numeric(12, 2), default=0)
    allocation_method = Column(String(20), default="QTY")  # QTY | VALUE
    total_landed = Column(Numeric(12, 2), default=0)
    allocated_json = Column(Text, nullable=True)  # per-item allocated cost breakdown
    created_at = Column(DateTime, server_default=func.now())

# ==============================================================
# PROCUREMENT — PURCHASE RETURNS + DEBIT NOTES (Phase 3)
# ==============================================================
class PurchaseReturn(Base):
    __tablename__ = "purchase_returns"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    return_no = Column(String(64), nullable=False, index=True)
    debit_note_no = Column(String(64), nullable=True, index=True)
    vendor_id = Column(String(50), ForeignKey("master_data.id"), nullable=False, index=True)
    po_id = Column(Integer, nullable=True)
    grn_ref = Column(String(64), nullable=True)
    reason = Column(Text, nullable=True)
    total_qty = Column(Numeric(15, 4), default=0)
    total_amount = Column(Numeric(12, 2), default=0)
    status = Column(String(20), default="OPEN")  # OPEN | COMPLETED | CANCELLED
    erpnext_debit_note = Column(String(140), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class PurchaseReturnLine(Base):
    __tablename__ = "purchase_return_lines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    return_id = Column(Integer, ForeignKey("purchase_returns.id"), nullable=False, index=True)
    master_fg_id = Column(String(50), nullable=True)
    item_code = Column(String(100), nullable=True)
    qty = Column(Numeric(15, 4), default=0)
    rate = Column(Numeric(12, 2), default=0)
    amount = Column(Numeric(12, 2), default=0)
    remarks = Column(Text, nullable=True)

# ==============================================================
# PROCUREMENT — ACCOUNTS PAYABLE (Phase 3)
# ==============================================================
class AccountsPayable(Base):
    __tablename__ = "accounts_payable"
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    vendor_id = Column(String(50), ForeignKey("master_data.id"), nullable=False, index=True)
    invoice_ref = Column(String(100), nullable=True)       # vendor invoice / GRN ref
    po_id = Column(Integer, nullable=True)
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    paid_amount = Column(Numeric(12, 2), default=0)
    due_date = Column(DateTime, nullable=True)
    paid = Column(Boolean, default=False)
    paid_at = Column(DateTime, nullable=True)
    payment_ref = Column(String(100), nullable=True)
    status = Column(String(20), default="OPEN")  # OPEN | PARTIAL | PAID | OVERDUE
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
