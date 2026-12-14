# ONNerp — Barcode + POS + Multi-Store Plan

**Status:** DESIGN PHASE — not yet implemented
**Created:** 2026-12-13
**Supersedes:** none (additive to HANDOVER.md)

---

## Confirmed business model (from discussion 2026-12-13)

### Two inbound flows at tenant level
1. **Outward Purchase Order (tenant FG buy)** — tenant buys finished garments
   from an external **FG supplier**. Builds tenant-level FG stock.
2. **Production (in-house)** — tenant manufactures FG via the 10-stage
   buyer-order pipeline. Builds tenant-level FG stock.

### Two downstream flows
1. **Stock Transfer Request (tenant → store)** — retail store requests stock
   from tenant warehouse. After approval, units move via scan-out / scan-in.
   No money, no supplier PO.
2. **POS Sale (store → customer)** — store scans out on sale. Status flips to SOLD.

### Barcode minting
- **Minted ONCE at stock build at tenant level**, regardless of source.
- **Never minted at store.** Stores only receive, hold, transfer, sell.
- **One barcode per physical unit. Same barcode used for:**
  - POS scan-out (sale)
  - Warehouse scan (traceability: buyer order, stage, inspection, store)
  - Returns / warranty lookup
  - Stock transfers (scan-out at source, scan-in at destination)

### Retail store = POS outlet
- POS is a **retail store outlet** with its own billing app (per store).
- Store buys stock from tenant via **Stock Transfer Request**, NOT a PO.
- Store is both a **party** (`master_data.category='RETAIL_STORE'`) and a
  **system entity** (`stores` table) for POS login, stock holding, barcode routing.

---

## Party types (master_data.category) — LOCKED
- `BUYER`
- `RM_SUPPLIER`
- `FG_SUPPLIER`   (NEW — tenant buys FG from these)
- `RETAIL_STORE`  (NEW — store is also a party in unified list)

All `business_id` scoped. Same schema.

---

## Multi-store model — LOCKED
- One tenant → **unlimited stores**.
- Store entity types: `WAREHOUSE | GODOWN | RETAIL_STORE | POS`
- A `RETAIL_STORE` also acts as POS counter.

---

## Tenant segregation / anti-leak — LOCKED
Three levels:
1. **Tenant → Tenant**: complete isolation via `business_id` on every table.
2. **Store → Store within tenant**: store-scoped users see only their store;
   tenant admin sees all stores.
3. **Godown → Godown**: same as store-to-store.

Implementation: `users.store_id` nullable column.
- `store_id = NULL` → tenant admin (sees all stores under `business_id`)
- `store_id = 'ST-...'` → store-scoped user (sees only that store)

---

## Schema changes (TO IMPLEMENT — not yet done)

### 1. `stores` (new)
```
id              varchar(50) PK          e.g. "ST-KOL-PARK-01"
business_id     varchar(50) FK businesses.id  NOT NULL
name            varchar(200) NOT NULL
code            varchar(50)  UNIQUE per business
type            varchar(20)  NOT NULL  -- WAREHOUSE | GODOWN | RETAIL_STORE | POS
address         text
contact_person  varchar(100)
contact_no      varchar(50)
is_active       boolean default true
created_at      timestamp default now()
```

### 2. `users.store_id` (add column)
```
store_id varchar(50) FK stores.id NULLABLE
```
NULL = tenant admin. Non-null = store-scoped.

### 3. `fg_units` (new)
One row per physical garment unit.
```
id                bigserial PK
barcode           varchar(64) UNIQUE NOT NULL   -- the printed value
business_id       varchar(50) NOT NULL
store_id          varchar(50) FK stores.id NULL  -- NULL until stocked
master_fg_id      varchar(50) FK master_fg.id    -- SKU (design/color/size)
source            varchar(20) NOT NULL  -- PRODUCTION | PURCHASE
buyer_order_id    varchar(50) FK buyer_orders.id NULL  -- if from production
outward_po_id     varchar(50) NULL      -- if from tenant FG purchase
stage_ledger_id   bigint FK stage_transitions.id NULL  -- which FG inspection minted it
status            varchar(20) NOT NULL DEFAULT 'IN_STOCK'
                  -- IN_STOCK | IN_TRANSIT | SOLD | RETURNED | DAMAGED
minted_at         timestamp NOT NULL DEFAULT now()
sold_at           timestamp NULL
```

### 4. `stock_transfers` (new)
One row per unit per transfer (scan-based).
```
id                bigserial PK
business_id       varchar(50) NOT NULL
barcode           varchar(64) FK fg_units.barcode NOT NULL
from_store_id     varchar(50) FK stores.id NOT NULL
to_store_id       varchar(50) FK stores.id NOT NULL
status            varchar(20) NOT NULL  -- IN_TRANSIT | COMPLETED | CANCELLED
scanned_out_at    timestamp NOT NULL
scanned_out_by    integer FK users.id
scanned_in_at     timestamp NULL
scanned_in_by     integer FK users.id
```

### 5. `pos_orders` (new)
```
id                bigserial PK
business_id       varchar(50) NOT NULL
store_id          varchar(50) FK stores.id NOT NULL
cashier_id        integer FK users.id
total_amount      numeric(12,2) NOT NULL
paid_amount       numeric(12,2) NOT NULL
payment_method    varchar(20)  -- CASH | CARD | UPI | CREDIT
status            varchar(20)  -- OPEN | PAID | VOID | REFUNDED
created_at        timestamp default now()
```

### 6. `pos_order_lines` (new)
```
id                bigserial PK
pos_order_id      bigint FK pos_orders.id
barcode           varchar(64) FK fg_units.barcode NOT NULL
sku_id            varchar(50) FK master_fg.id
unit_price        numeric(10,2) NOT NULL
```

---

## Barcode format — RECOMMENDED
`ONN-{business_short}-{seq}` — e.g. `ONN-1-000317`

- Pure serial, no SKU embedded. DB lookup on scan returns SKU + full history.
- Short → scan-reliable at POS.
- Code128 or QR — TBD.
- Sequence per `business_id`.

---

## Milestone order — RECOMMENDED (pending user confirm)
**X → Z → Y**
1. **X: Foundation** — `stores`, `fg_units`, minting hook, barcode generator, label print UI
2. **Z: Multi-store** — `stock_transfers`, scan-in/scan-out, godown↔store↔godown
3. **Y: POS** — `pos_orders`, `pos_order_lines`, standalone POS UI

Rationale: can't transfer or sell what can't be scanned.

---

## Print + export requirements
- **Print Labels UI** — pick batch of `FGUnit`s (by SKU / order / date), preview, print.
- **Formats:**
  - PDF (universal) — primary
  - ZPL (Zebra raw text) — industry standard
  - CSV (barcode, SKU, description) — Dymo/Brother/Excel
- Skip individual PNG/SVG — bundled inside PDF.

---

## Scanner input requirements
- Hardware scanner: USB HID, acts as keyboard — `<input autofocus>` + Enter.
- Manual entry fallback.
- Phone camera (optional, later): `html5-qrcode` or `zxing`.

---

## Standalone POS app per store
- Separate `pos.html` — smaller, PWA-installable, tablet-ready.
- Session: same `/api/auth/login`, JWT carries `store_id` when logged in as store user.
- Backend: same FastAPI, queries auto-scoped to JWT's `store_id` when not tenant admin.

---

## What exists now (verified 2026-12-13)
| Item | Status |
|---|---|
| 10-stage workflow screens (UI) | ✅ all 6 missing screens exist; routes 200 |
| POS in backend | ❌ none |
| POS in frontend | ❌ HTML stubs only |
| `stores` table | ❌ not created |
| `fg_units` table | ❌ not created |
| `stock_transfers` table | ❌ not created |
| `pos_orders` / `pos_order_lines` | ❌ not created |
| `users.store_id` column | ❌ not created |
| `master_data.category` new values | ⚠️ free-text, no schema change |
| Barcode generator | ❌ none |
| Label printing UI | ❌ none |
| Scanner input | ❌ none |

---

## Existing data (verified 2026-12-13)
- Businesses: BIZ-ONN-001 (onn), BIZ-SM-791 (sheriff-menswear), BIZ-SYS-001 (platform-admin)
- Users: admin@onnerp.com (BIZ-ONN-001), nawnitnihal@gmail.com (BIZ-SYS-001), nihalnawnit@gmail.com (BIZ-SM-791)
- Buyers: 2, Suppliers: 2, Buyer orders: 3, Inventory: 0

---

## Open questions (blocking implementation)
1. **Barcode symbology:** Code128 (linear) vs QR (2D, mobile)? Recommendation: **QR**.
2. **Barcode string format:** `ONN-{short}-{seq}` or `ONN-{short}-{fg}-{seq}`? Recommendation: **short form only**.
3. **Sequence scope:** per business (recommended) or global?
4. **Direct-sell minting route:** which screen? Recommendation: **new "Direct Stock Intake"**.
5. **Stores created how?** Admin add-store form — new admin screen. Confirm.
6. **Stock transfer approval:** tenant admin only? Recommendation: **yes**.

---

## Next session — first command
```bash
cd ~/ONNerp && docker compose ps --format "table {{.Name}}\t{{.Status}}" && git log --oneline -3 && head -60 BARCODE_POS_PLAN.md
```

## Do NOT do
- Do not create tables yet — open questions need answers.
- Do not touch `fg_inspection.py` minting until table exists.
- Do not touch POS UI until `stores` + `fg_units` exist.

---

# ADDENDUM — 2026-12-13 (Session 2)

## POS delivery surfaces — THREE, all equivalent

| Surface | What it is | When to use |
|---|---|---|
| **PWA (pos.html)** | Browser-based, installable, offline-first | Tablet at counter, Chromebook, quick deployment |
| **Android app** | Native app (Capacitor or React Native), wraps the same PWA/JS, adds hardware access | Store with Android POS terminals, Bluetooth printer, UPI intent |
| **Desktop wrapper** | Electron or Tauri around the same web UI | High-volume store, legacy Windows POS terminals |

**All three talk to the same `/api/*` backend.** Same code core, different shell.

---

## Offline-first architecture (PWA)

**Why:** Ginesys parity requires billing to continue when internet drops. Cloud POS claims "offline fallback support". POSNext (open-source ERPNext POS) is the reference implementation.

**Mechanism:**
1. **Service Worker** caches the POS app shell (HTML/JS/CSS) on first load → app opens offline.
2. **IndexedDB** stores:
   - SKU catalog (design, colour, size, price, tax)
   - `fg_units` snapshot (barcode → SKU → status)
   - Pending invoice queue
3. **Offline sale** → written to IndexedDB queue with `offline_id` (client-generated UUID).
4. **On reconnect** → sync worker pushes queued invoices to `POST /api/pos/sync`.
5. **Server deduplication** → `offline_id` unique constraint prevents double-posting.
6. **Response** → server returns real `pos_order_id`; client marks queue entry synced.

**Constraint:** HTTPS required for Service Worker. Cloudflare tunnel already provides this.

---

## Android POS app

**Why:** Ginesys has Desktop POS and Mobile POS (Android). You need the same for stores that use Android terminals (Sunmi, iMin, etc.).

**Stack recommendation:** **Capacitor** — wraps the same `pos.html` + JS into an Android app. Minimal rewrite, native access to:
- Bluetooth thermal printers
- USB OTG printers
- Camera barcode scanner (fallback to hardware)
- UPI intent (launch GPay/PhonePe/Paytm with amount pre-filled)
- Local SQLite mirror of IndexedDB (survives app restarts)

**Alternative:** React Native — full native, but doubles the codebase. **Capacitor wins** because it reuses your existing `pos.html`.

---

## Indian payment channels

POS must accept all major Indian tender types:

| Method | Implementation |
|---|---|
| **Cash** | Manual entry, change calculation, shift cash reconciliation |
| **Card (debit/credit)** | Physical EDC terminal (external) OR online card if terminal API present. Log `payment_method='CARD'`, `ref_no` optional |
| **UPI (GPay/PhonePe/Paytm/BHIM)** | Two modes: (a) **Static QR** printed at counter — customer pays, cashier confirms manually; (b) **Dynamic UPI intent** — Android app launches UPI app with amount pre-filled, returns transaction ref |
| **Wallet** | Paytm wallet, PhonePe wallet — same as UPI intent |
| **Gift voucher** | `payment_method='GIFT_VOUCHER'`, validate code server-side |
| **Credit (khata)** | For known customers — deferred payment, ledger entry |
| **Split tender** | Multiple payment methods per order (e.g. ₹500 cash + ₹1500 card) |
| **EMI** | Card EMI or Bajaj Finserv — logged as `payment_method='EMI'`, deferred settlement |

**India-specific must-haves:**
- **GST-compliant invoice** with GSTIN, HSN, tax breakup (CGST/SGST/IGST), invoice number format
- **E-invoice IRN generation** (mandatory for turnover > ₹5 Cr) — push to IRP via GSP (ClearTax, Masters India, or direct NIC API)
- **E-way bill** for inter-state movement > ₹50,000 (future — for dispatch, not POS)

---

## Bill printing hardware compatibility

POS must print to whichever printer the store has:

| Printer type | Connection | Protocol | Notes |
|---|---|---|---|
| **Thermal 58mm** | USB, Bluetooth, Network | ESC/POS | Most common Indian POS printer (Epson TM-T82, TVS RP-3160) |
| **Thermal 80mm** | USB, Bluetooth, Network | ESC/POS | Larger invoice, standard for GST bills |
| **A4 laser/inkjet** | USB, Network | System print driver | Full-page invoice with logo, GST details |
| **Label printer** | USB, Bluetooth | ZPL (Zebra), TSPL (TSC) | Barcode labels for FG units |
| **Android POS built-in** | Internal | Vendor SDK | Sunmi, iMin, Telpo have built-in 58mm printers |

**Implementation strategy:**

| Surface | Printing method |
|---|---|
| **PWA (browser)** | `window.print()` for A4; ESC/POS via WebUSB (thermal); Bluetooth via Web Bluetooth API |
| **Android app** | Native ESC/POS SDK (Capacitor plugin); Bluetooth; USB OTG |
| **Desktop** | `window.print()`; raw ESC/POS via local print server |

**Recommendation:**
- **Phase 1 (PWA):** A4 via `window.print()` — works everywhere, no driver install
- **Phase 2 (Android):** ESC/POS via Capacitor plugin — thermal 58/80mm
- **Phase 3:** WebUSB / Bluetooth for PWA thermal printing (limited browser support, but viable on Chrome/Edge)

---

## Ginesys feature-parity checklist (POS)

| Ginesys capability | ONNerp v1 | ONNerp v2 |
|---|---|---|
| Barcode scan at checkout | ✅ | |
| Offline billing | ✅ | |
| GST invoice | ✅ | |
| Returns/exchanges | ✅ | |
| Multi-tender payments | ✅ | |
| UPI intent | ✅ (Android) | ✅ (PWA QR) |
| Card via EDC | ✅ (log ref) | |
| Promotions engine (Buy X Get Y, tiered) | ❌ | ✅ |
| Gift vouchers | ❌ | ✅ |
| Store petty expenses | ❌ | ✅ |
| Shift open/close + cash recon | ✅ | |
| E-invoice IRN | ❌ | ✅ |
| Android native app | ✅ | |
| Thermal printer (Android) | ✅ | |
| Thermal printer (PWA) | ❌ | ✅ |
| Multi-store, multi-counter | ✅ | |
| Real-time stock sync | ✅ | |

---

## Grand scheme update — 5 layers (was 4)

| Layer | What | Stack |
|---|---|---|
| **1. Frontend (ERP UI)** | `index.html` + `app.js` | Static HTML/JS, served by FastAPI |
| **1b. Frontend (POS)** | `pos.html` (PWA + Android) | Static + Service Worker + Capacitor |
| **2. Additional logic** | FastAPI + Postgres | Workflow, auth, multi-tenant |
| **3. Tally compatibility** | `app/tally/` | XML exporters |
| **4. ERPNext** | v15 Docker | Money/stock truth |

Layer 1 and 1b share the same `/api/*` backend. POS is a different UI shell, not a different backend.

---

## Updated milestone order

**X → Z → Y → Y2**
1. **X: Foundation** — `stores`, `fg_units`, minting, barcode generator, label print
2. **Z: Multi-store** — `stock_transfers`, scan-in/scan-out
3. **Y: POS v1** — `pos_orders`, PWA, offline queue, GST invoice, thermal print (Android)
4. **Y2: POS v2** — promotions, gift vouchers, e-invoice IRN, WebUSB thermal on PWA

---

## Added open questions (from addendum)

7. **Android build toolchain** — Capacitor (recommended) or React Native?
8. **ESC/POS library** — `python-escpos` (server-side render) or native (Android SDK)?
9. **UPI dynamic intent** — direct UPI deep-link (`upi://pay?...`) or payment gateway?
10. **E-invoice IRN** — in v1 or v2? Depends on your turnover.
11. **Card EDC integration** — physical terminal (no integration) or Pinelabs/Razorpay API?

---

# ADDENDUM #2 — 2026-12-13 (Session 2, cont.)

## QR payload design — FINAL

**QR encodes:** `https://onnerp.officesofnawnitnihal.com/s/{scan_token}`

Where `scan_token` = 16-char lowercase hex (64 bits, e.g. `7f3a9c2e8d1b4f6a`).
- **Opaque.** Unrelated to `barcode_id`. Cannot be enumerated (2^64 space).
- **Revocable.** Rotate by updating `fg_units.scan_token`.
- **Generic-scanner-safe.** Landing page only exposes a branded message — no SKU, no price, no tenant data.

### Two scan paths

| Scanner | Path | Result |
|---|---|---|
| **Generic QR reader** (phone camera, browser) | `GET /s/{token}` (public, rate-limited) | Branded landing page: OfficesONN GIF + "Get ONNerp. Connect with our admin." |
| **ONNerp app / hardware scanner** | Extract token → `GET /api/fg-unit/scan-by-token/{token}` (JWT) | Full unit data: barcode, SKU, status, store, traceability |

### Two identifiers per unit

`fg_units`:
- `barcode_id` — `ONN-1-000317` (human-readable, internal — printed under QR as text, used in ERPNext, invoices, reports)
- `scan_token` — `7f3a9c2e8d1b4f6a` (what's in the QR, opaque, revocable)

QR only carries `scan_token`. `barcode_id` is never in the QR.

### Landing page (`GET /s/{token}`)
- Serves `app/frontend/public/scan-landing.html`
- Variables filled: none (static, no data leak — even valid vs invalid token returns same page shape)
- Content:
  - Animated OfficesONN logo GIF
  - Headline: **"Get ONNerp."**
  - Subtext: **"Connect with our admin."**
  - Contact link (mailto or WhatsApp — TBD)
- Rate-limited: 10 req/min/IP
- **Does NOT confirm token validity.** A valid token and invalid token look the same to a stranger.

### ENV
```
SCAN_BASE_URL=https://onnerp.officesofnawnitnihal.com
```
Used to build QR payload. Changeable without re-minting units — QR regenerated at print time from `SCAN_BASE_URL + '/s/' + scan_token`.

---

## Milestone X — Foundation (STARTING)

### Step X1: schema
New tables + `users.store_id`:
- `stores`
- `fg_units` (with `barcode_id` + `scan_token` both unique)
- `stock_transfers`
- `pos_orders`, `pos_order_lines`
- `users.store_id` column (nullable)

### Step X2: barcode generator + token generator
- `barcode_id` format: `ONN-{business_short}-{seq:06d}` via `SequenceCounter`
- `scan_token` format: `secrets.token_hex(8)` = 16 hex chars

### Step X3: minting hook in `fg_inspection.py`
- On FG Inspection PASS → for each passed unit → create one `fg_units` row
- `source='PRODUCTION'`, `buyer_order_id`, `stage_ledger_id` filled
- `status='IN_STOCK'`, `store_id=NULL` (tenant-level, unassigned)

### Step X4: minting hook in `grn.py` (Outward PO)
- On tenant FG purchase GRN → same minting, `source='PURCHASE'`, `outward_po_id` filled

### Step X5: QR generation + label print
- `GET /api/fg-unit/{barcode_id}/qr.png` → PNG of QR
- `GET /api/fg-unit/labels.pdf?ids=...` → A4 sheet, N per row, code + brand
- `GET /api/fg-unit/labels.zpl?ids=...` → ZPL text file

### Step X6: landing page
- `app/frontend/public/scan-landing.html` + `app/frontend/public/scan-assets/officesonn.gif`

### Step X7: scan API
- `GET /s/{token}` → serves landing page (public)
- `GET /api/fg-unit/scan-by-token/{token}` → unit data (JWT)

### Acceptance
- Fresh FG Inspection PASS mints units with `barcode_id` + `scan_token`
- Scanning QR with phone → branded landing
- Scanning QR in ONNerp app → unit data
- Printing labels produces QR + barcode text

---

# ADDENDUM #3 — 2026-12-14 (RBAC & Domains)

## RBAC implementation
- `users.role`: `admin` | `manufacturing` | `cashier`
- `users.store_id`: `NULL` (tenant-wide) or `ST-...` (store-scoped)
- Frontend hides/shows menus based on decoded JWT role.
- Backend enforces data isolation via `store_id` in JWT; ignores any query params that try to bypass store scope.

## Domain separation
- **Manufacturing Menu:** Buyer Order, BOM, RM Order, RM Inspection, GRN, Issue RM, Internal FG, FG Inspection.
- **Purchase Menu:** Vendor PO (FG Supplier), Vendor GRN.
- **Retail Menu:** POS Billing, Store GRN, Stock Transfer Request, Returns.
