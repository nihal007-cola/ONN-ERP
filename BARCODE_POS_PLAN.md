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
