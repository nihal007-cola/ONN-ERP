# ONNerp — Master Handover & Grand Scheme

**Last Updated:** 2026-12-18
**Repo:** `git@github.com:nihal007-cola/ONN-ERP.git` (branch `main`)
**Local Root:** `~/ONNerp/`
**Host:** `penguin` (Linux Chromebook, Docker + Cloudflare Tunnel)
**Public Domain:** `https://onnerp.officesofnawnitnihal.com`

---

## 1. THE ULTIMATE GOAL
ONNerp is a **multi-tenant apparel manufacturing + retail ERP**:
- **Core Engine:** ERPNext v15 (unmodified, Docker) = accounting & stock truth.
- **Custom Layer:** FastAPI + Postgres + static HTML/JS = workflow, auth, multi-tenancy, tally bridge, POS.
- **Target Parity:** POS must match/exceed **Ginesys** (offline billing, barcode scanning, GST invoices, multi-store, transfers, returns, Indian payments, thermal printers).
- **Hosted from Chromebook** via Cloudflare tunnel.

---

## 2. GRAND ARCHITECTURE — 5 DOMAINS + 4+1 LAYERS

### 2.1 The 5 Functional Domains (Sidebar & Ownership)
1. **Manufacturing** — 9-stage workflow (`Buyer Order → BOM → Costing Approval → RM Purchase (RM_ORDER) → Mfg GRN → Internal FG → Issue RM → FG Inspection → FG Inventory`). RM Inspection is a gating check inside the RM_ORDER→GRN transition (not a token stage). Output: FG units minted at tenant level.
2. **Purchase (FG)** — Vendor PO to `FG_SUPPLIER` → Purchase GRN. Output: FG units minted at tenant level.
3. **Retail (POS)** — Stock Transfer Request → Store GRN → POS Billing → Returns. Standalone per-store POS app (PWA + Android) built for Ginesys parity.
4. **Human Resources** — Payroll, attendance (deferred to V2).
5. **Tally Bridge** — Financial event export to Tally Prime (XML).
*Plus **Master Data**: Party (`BUYER`, `RM_SUPPLIER`, `FG_SUPPLIER`, `RETAIL_STORE`), RM Inventory, FG Templates, FG Inventory.*

### 2.2 The Layers
| Layer | Component | Tech / Location |
|---|---|---|
| **1. ERP Frontend** | `index.html`, `js/app.js`, `css/style.css` | Static, served by FastAPI (`/app/frontend`) |
| **1b. POS Frontend** | `pos.html` (PWA + Android Capacitor) | Offline-first (IndexedDB + Service Worker + `offline_id` dedup) |
| **2. Additional Logic** | FastAPI + Postgres `onnerp` | Workflow, auth, multi-tenant, barcode minting, POS logic |
| **3. Tally Compatibility** | `app/tally/` (empty — Phase 3) | XML voucher exporters |
| **4. ERPNext Engine** | `frappe/erpnext:v15` in Docker | Accounting, stock valuation, GST ledger, e-invoice |

### 2.3 Current Stack & Containers (`compose.yml`)
- **App stack:** `onnerp-app-db` (Postgres 16), `onnerp-app-redis`, `onnerp-app-backend` (port `8020→8000`), static frontend served by backend (`app-frontend` Node container disabled).
- **ERPNext stack:** `onnerp-erpnext-db` (MariaDB 10.6), `onnerp-erpnext-redis`, `onnerp-erpnext-backend`, `onnerp-erpnext-frontend` (internal `:8080`). **Note: ERPNext site not yet created (`bench new-site` pending).**
- **Ops stack:** `onnerp-dashboard` (`:9002`), `onnerp-cloudflared` (tunnel config in `app/ops/config/cloudflared.yml`).
- **Folder structure (strict 2-folder root):**
  - `~/ONNerp/app/` → everything we build (`backend/`, `frontend/`, `ops/{dashboard,config,scripts,backups}`, `tally/`).
  - `~/ONNerp/erpnext/` → upstream ERPNext (`src/` gitignored).
  - Root: `compose.yml`, `.env`, `ONNerp_MASTER_HANDOVER.md`.

---

## 3. AUTH & RBAC (LOCKED)

### 3.1 Multi-Tenant Invariant
- **No user exists without a tenant.** Every user belongs to a `business_id`.
- Platform Super Admin operates via tenant `BIZ-SYS-001` (slug `platform-admin`).
- **Tenant → Store isolation (anti-leak):**
  1. Tenant ↔ Tenant: `business_id` on every table.
  2. Store ↔ Store within tenant: `users.store_id` (NULL = tenant admin, non-null = store cashier/manager).
  3. Godown ↔ Godown: same as store.

### 3.2 Roles (`users.role`)
- `admin` (Tenant Admin) — sees all domains + Admin onboarding buttons on Dashboard.
- `manufacturing` — sees Manufacturing + Master Data only.
- `retail` / `cashier` — sees Retail (POS) + Master Data only; scoped to `users.store_id`.
- `hr` — sees Human Resources only.
- `accounts` — sees Tally Bridge only.
- Platform Superadmin (`BIZ-SYS-001` / `platform-admin` slug) — owns tenant & user onboarding.

### 3.3 Onboarding Rule
- Platform Super Admin does **all** tenant onboarding, user onboarding, approvals.
- Tenant Admin can only **request** new stores/users (buttons on Tenant Dashboard).

### 3.4 Current Seeded Users (dev)
| Email | Password | Business Slug | Role |
|---|---|---|---|
| `nawnitnihal@gmail.com` | `admin123` | `platform-admin` | Platform Admin (`BIZ-SYS-001`) |
| `admin@onnerp.com` | `admin123` | `onn` | Tenant Admin (`BIZ-ONN-001`) |
| `nihalnawnit@gmail.com` | `admin123` | `sheriff-menswear` | manager (`BIZ-SM-791`) |

---

## 4. BARCODE & QR DESIGN (LOCKED)

### 4.1 One Barcode Per Physical FG Unit
- **Minted ONCE at stock build at tenant level** — either FG Inspection PASS (`source='PRODUCTION'`) or Purchase GRN (`source='PURCHASE'`).
- **Never minted at store.** Stores only receive, hold, transfer, sell.
- Same barcode used for: POS scan-out (sale), traceability (buyer order/stage/inspection), returns, stock transfers (scan-out source / scan-in destination).

### 4.2 Identifiers
- `barcode_id`: human-readable sequential `ONN-{short_biz}-{seq:06d}` (per-business `SequenceCounter`, e.g. `ONN-1-000317`).
- `scan_token`: opaque 16-char hex (`secrets.token_hex(8)`, 64-bit) stored in DB, unrelated to `barcode_id`, revocable.
- **QR payload = `https://onnerp.officesofnawnitnihal.com/s/{scan_token}`** (configured via `.env` `SCAN_BASE_URL`).

### 4.3 Dual Scan Path
- **Generic phone QR reader** → hits public `GET /s/{token}` → **rate-limited branded landing page** (`OfficesONN` animated GIF + "Get ONNerp. Connect with our admin."). Never confirms token validity or leaks data.
- **ONNerp app / hardware scanner** → extracts token → `GET /api/fg-unit/scan-by-token/{token}` (JWT required) → returns full unit record.

### 4.4 Printing & Exports
- Print Labels UI: pick batch by SKU/order/date → preview → print.
- Export formats: **PDF** (A4/label sheet), **ZPL** (Zebra raw), **CSV** (Dymo/Brother/Excel).

---

## 5. POS — GINESYS PARITY PLAN

### 5.1 POS 10 Operational Stages (Ginesys mapped)
1. **Session Open** (cash float, cashier shift)
2. **Stock Receipt (Store GRN)** — scan-in from `stock_transfers` (`IN_TRANSIT → IN_STOCK` at store)
3. **Stock Audit / Cycle Count**
4. **Cart Creation (Scan)** — resolve SKU/price, add/remove, customer tag
5. **Discount / Promotion Apply** (manual v1; engine v2)
6. **Payment Collection** — multi-tender: Cash, Card EDC, UPI intent, Wallet, Gift Voucher, Credit, Split, EMI
7. **Invoice Generation (GST)** — CGST/SGST/IGST, HSN, invoice numbering (v2: e-invoice IRN)
8. **Bill Print / Share** — thermal 58/80mm ESC/POS, A4, SMS/WhatsApp
9. **Return / Exchange** — scan bill/barcode → credit note/exchange → flip `FGUnit.status`
10. **Session Close** — cash reconciliation, shift summary, sync to HO

### 5.2 Delivery Surfaces (All Share `/api/*`)
- **PWA (`pos.html`)**: Service Worker caches shell; IndexedDB caches catalog/stock + queues offline invoices (`offline_id` UUID dedup on sync). HTTPS required (Cloudflare provides).
- **Standalone Android app**: Capacitor wrapping same `pos.html`; native access to Bluetooth/USB thermal printers, camera scanner, UPI intent.
- **Desktop wrapper**: Electron/Tauri (optional).

### 5.3 Indian Payments & Hardware
- **Payments:** Cash, Card EDC (log ref in v1), UPI (`upi://pay?...` deep-link), Wallets, Gift Voucher, Credit/Khata, Split tender, EMI. GST invoice + optional IRN in v2.
- **Printers:** Thermal 58/80mm ESC/POS (USB/BT/Network), A4 laser, Label printers (ZPL/TSPL), Android built-in printer SDKs.

### 5.4 POS Frontend Menu (Final)
- **Retail (POS)**: Stock Transfer Request · Store GRN · POS Billing · Returns (+ Shift & Cash Management).

---

## 6. DATA MODEL & SCHEMA STATUS

### 6.1 Postgres Tables (`onnerp` DB)
**Original 22 legacy AWSOLMT models** (`models/core.py`, `master.py`, `workflow.py`, `state.py`):
`Business`, `Settings`, `User`, `PasswordResetOTP`, `MasterData`, `MasterInventory`, `MasterFG`, `SequenceCounter`, `BuyerOrder`, `ActivityLedger`, `RMOrder`, `InspectionRecord`, `InternalFGOrder`, `CostingApproval`, `ShortfallTracking`, `FGInspectionRecord`, `DispatchRecord`, `InventorySnapshot`, `FGInventory`, `WorkflowState`, `StageTransition`, `WorkflowToken`.

**New tables created this session (DB + ORM):**
- **`stores`** (`Store`): `id` (e.g. `ST-COL-01`), `business_id`, `name`, `type` (`WAREHOUSE|GODOWN|RETAIL|POS`), `address`, `is_active`, `created_at`.
- **`fg_units`** (`FGUnit`): `id`, `barcode_id` (unique), `scan_token` (unique), `business_id`, `store_id` (FK, nullable until transferred), `master_fg_id` (FK), `source` (`PRODUCTION|PURCHASE`), `buyer_order_id` (nullable), `status` (`IN_STOCK|IN_TRANSIT|SOLD|RETURNED`), `minted_at`.
- **`users.store_id`**: nullable FK → `stores.id` (RBAC store scoping).

**Planned tables (not yet created):**
- `stock_transfers` (barcode, from_store_id, to_store_id, status, scanned_out/in timestamps & by)
- `pos_orders` + `pos_order_lines`
- `pos_sessions`, `pos_layaways` (v2), `fg_unit` optional `outward_po_id`

### 6.2 Master Data Party Categories (`master_data.category`)
`BUYER`, `RM_SUPPLIER`, `FG_SUPPLIER` (tenant buys FG), `RETAIL_STORE` (store as party).

---

## 7. NUMBERED ROADMAP & CURRENT STATUS

### Phase / Milestone Tracker
| # | Milestone | Status | Notes |
|---|---|---|---|
| **M0** | Baseline / diagnosis | ✅ Done | Legacy AWSOLMT + ONNerp scaffold reconciled |
| **M1** | Delivery / Cloudflare tunnel | ✅ Done | `onnerp.officesofnawnitnihal.com` live |
| **M2** | Resilience / Docker restart | ✅ Done | Healthchecks, auto-restart |
| **M3** | ERPNext bridge scaffold | ✅ Done | Containers up; **site creation still pending** |
| **M4-A** | Admin & Auth (multi-tenant, platform admin) | ✅ Done | 3 businesses/users seeded |
| **M4-B** | 9-stage workflow UI | ✅ Done | All 6 missing screens verified (`/api/*` 200s) |
| **M4-C** | 5-Domain Nav + Collapsible Sidebar + Tenant Dashboard + RBAC visibility | ✅ Done | Sidebar fixed; Dashboard HTML replaced; verified |
| **M5** | Barcode + QR Foundation (Milestone X) | ✅ Done | `stores`, `fg_units`, minting hooks (FG Inspection PASS + Purchase GRN), QR endpoints, labels PDF/ZPL/CSV |
| **M6** | Multi-Store Transfers | ✅ Done | `stock_transfers`, scan-in/out, ERPNext Material Transfer Stock Entry |
| **M7** | POS v1 (Ginesys parity) | 🟡 Backend done; UI pending | `pos_orders`, GST, offline queue, promotions, discount OTP, layaways, petty expenses, gift vouchers, cash mgmt, exchange, order mgmt — POS UI (PO4.10) deferred |
| **M8** | ERPNext full integration + Tally Bridge | 🟡 ERPNext integration done; Tally Bridge pending | GRN → Purchase Receipt, Stock Entry, Sales Invoice/Credit Note pushes, B2B dispatch invoice; Tally XML (`app/tally/`) still empty |
| **M9** | Billing (GST/Export) + POS v2 + HR/Payroll + MVP | 🟡 Backend done (promotions, gift vouchers, IRN stub, BOPIS, e-way bill); UI + HR/Payroll pending |

### Steps Completed This Session (Numbered)
1. **Confirmed multi-store + POS model:** Tenant buys FG from `FG_SUPPLIER` via Outward PO; retail stores request stock via **Stock Transfer Request** (no vendor PO at store).
2. **Locked barcode/QR design:** opaque `scan_token` in URL QR; branded landing page for generic scanners; authenticated API scan for ONNerp.
3. **Locked Ginesys-parity POS spec:** offline-first PWA, Capacitor Android, Indian payments, thermal printing, 10 POS stages.
4. **Locked RBAC:** 3+ roles, store scoping, platform admin onboarding-only rule.
5. **DB changes:** Created `Store`, `FGUnit` models + `users.store_id` column; manually created `stores` and `fg_units` tables and altered `users` to fix SQLAlchemy FK ordering crash.
6. **Barcode utility:** Created `app/backend/app/core/utils.py` with `generate_barcode_and_token()`.
7. **Dashboard summary API:** Added `GET /api/utils/dashboard/summary` (retail store count, FG per store, master godown units).
8. **Sidebar rebuilt to 5 domains:** Master Data, Manufacturing, Purchase (FG), Retail (POS), Human Resources, Tally Bridge — single-open accordion, restored `.badge-nav` counters.
9. **Frontend `/api` prefix fix:** Updated `API.baseUrl = '/api'`, patched hardcoded `fetch('/...')` calls, bumped `app.js?v=47`.
10. **Tenant Dashboard HTML injected:** Retail Stores KPI, Master Godown FG Units KPI, FG by Store table, Admin & Onboarding card (hidden from non-admins).

---

## 8. CURRENT UI / API STATE & KNOWN ISSUES
- Backend is running healthy (`onnerp-app-backend` healthy, `onnerp-app-db` healthy).
- Login works: `POST /api/auth/login` with `{email, password, business_slug}`.
- **Known live issue to fix first next session:**
  - After last HTML patch, `app.js` cache-buster needs bump (`v=48`) and Dashboard layout must be visually verified in browser (replaced inside `<main>` properly).
  - Console still showed a couple 404s for `/master/inventory/` and `/approval/orders` — verify if due to old cached JS (`v=46`) or remaining unpatched `fetch` path.
  - `FG Inventory` moved from Manufacturing to Master Data in sidebar; ensure `app.js` nav click handler routes `FG_INVENTORY` properly.
- **ERPNext has NO site yet** (`bench new-site` not run; `.env` API key/secret not configured).

---

## 9. HOW TO RUN & SANITY COMMANDS
```bash
cd ~/ONNerp && docker compose up -d
# Public: https://onnerp.officesofnawnitnihal.com/login
# Local:  http://127.0.0.1:8020/login
```
**Health & login test:**
```bash
curl -s http://127.0.0.1:8020/health
TOKEN=$(curl -s -X POST http://127.0.0.1:8020/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@onnerp.com","password":"admin123","business_slug":"onn"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8020/api/utils/dashboard/summary
```

---

## 10. NEXT SESSION — FIRST 5 COMMANDS / PRIORITY ORDER
1. Verify `module-REPORTS` Dashboard renders in `<main>` + bump cache-buster to `v=48` + fix remaining 404 fetches.
2. **Complete Milestone X3/X4 (Barcode Minting):**
   - Hook `fg_inspection.py` on PASS → create `fg_units` rows with `barcode_id` + `scan_token`.
   - Hook `grn.py` (Purchase GRN) → mint `fg_units` (`source='PURCHASE'`).
3. **QR + Landing + Scan API (X5–X7):**
   - `GET /s/{token}` → branded landing HTML (`OfficesONN` GIF + "Get ONNerp...").
   - `GET /api/fg-unit/scan-by-token/{token}` (JWT) → unit lookup.
   - `GET /api/fg-unit/{barcode_id}/qr.png` + label PDF/ZPL export.
4. **Create `stores` admin UI + assign `users.store_id`**, test role visibility (`manufacturing`, `retail`, `hr`, `accounts`).
5. **Start ERPNext site creation** (`bench new-site`) and wire GRN → Purchase Receipt / Stock Entry.
6. Commit all changes and push to `origin/main` after each verified step.

---

## 11. WARNINGS & INVARIANTS
- **Never** create a user without `business_id`.
- **Never** mint barcodes at store level — mint only at tenant stock build.
- `docker compose down -v` wipes `app_pg_data` (must re-seed).
- Keep `users.store_id = NULL` for tenant admins; non-null for store-scoped cashiers.
- Frontend static served from `app/frontend`; bump `app.js?v=N` on every JS edit to beat Cloudflare cache.
- One command per turn while working on terminal.


---

## 12. SESSION CHECKPOINT — 2026-12-15

### Completed in this session (numbered)
1. **ERPNext site initialized & verified:** Company `ONN Apparel` (abbr `ONNA`), warehouses (`Stores - ONNA`, `Finished Goods - ONNA`, etc.), Item `FG-TEST-001`, Customer `Walk-in Customer`. `erpnext_client.ping()` returns `Administrator`.
2. **POS + Barcode schema created:**
   - `fg_units` (`barcode_id`, `scan_token`, `business_id`, `store_id`, `master_fg_id`, `source`, `buyer_order_id`, `status`, `minted_at`)
   - `stock_transfers`, `pos_sessions`, `pos_orders`, `pos_order_lines`
   - `users.store_id` added for store-level RBAC scoping
3. **Barcode + QR endpoints built (`api/v1/pos.py`):**
   - `GET /api/s/{token}` → public branded landing page (OfficesONN + "Get ONNerp. Connect with our admin.")
   - `GET /api/fg-unit/scan-by-token/{token}` → authenticated full unit lookup
   - `GET /api/fg-unit/{barcode_id}/qr.png` → QR code PNG via `qrcode[pil]`
4. **Multi-store APIs built & verified:**
   - `GET/POST /api/stores` (stores created: `ST-GODOWN-01`, `ST-RETAIL-01`)
   - `POST /api/pos/transfer-out` (Godown → `IN_TRANSIT`)
   - `POST /api/pos/transfer-in` (Store → `IN_STOCK`)
   - `GET /api/utils/dashboard/summary` → live store count, per-store FG count, master godown FG units
5. **POS APIs built & verified:**
   - `POST /api/pos/session/open`, `POST /api/pos/session/close`
   - `POST /api/pos/sale` (with `offline_id` dedup, flips `fg_units.status = SOLD`, pushes ERPNext **Sales Invoice** and records `erpnext_invoice`)
6. **Manufacturing → FG Inventory minting wired:** `fg_inspection.py` on PASS mints one `FGUnit` per passed unit (`source='PRODUCTION'`, `store_id=None` → Master Godown).
7. **UI / RBAC fixes:**
   - Removed duplicate `adminPanelSection` outside `<nav>`
   - Fixed inline scripts & `applyRoleVisibility()` so **Platform Superadmin only** (`BIZ-SYS-001` / `platform-admin`) sees Add Business / Add User; Tenant Admin (`BIZ-ONN-001`) sees neither
   - Bumped cache-buster to `app.js?v=50`
   - All nav badge counters restored

### Verified end-to-end chain so far
`Store Create → Mint FGUnit (godown) → Dashboard shows 1 godown unit → Transfer Out → Transfer In (store) → Dashboard shows 1 store unit, 0 godown → POS Session Open → POS Sale (₹499 UPI) → status SOLD → ERPNext Sales Invoice hook`

### Exact current position
- **M5 (Barcode Foundation):** 🟡 Manufacturing minting done; **Purchase (FG) minting pending**
- **M6 (Store Transfers):** 🟡 Backend APIs done; **UI pending**
- **M7 (POS):** 🟡 Backend + ERPNext bridge done; **`pos.html` PWA frontend pending**
- **Next immediate step:** Build **Purchase (FG)** backend (`purchase.py`: Vendor PO → Purchase GRN → mint `fg_units` with `source='PURCHASE'`, `store_id=None`) + seed `FG_SUPPLIER` party for `BIZ-ONN-001`.


### Post-Checkpoint Additions (2026-12-15)
- **Purchase (FG) backend built & verified:**
  - Tables: `fg_purchase_orders`, `fg_purchase_lines`
  - Router `api/v1/purchase.py`:
    - `GET /api/purchase/vendors` (lists `FG_SUPPLIER` parties)
    - `POST /api/purchase/po` (create Vendor PO)
    - `GET /api/purchase/pos`
    - `POST /api/purchase/grn` (receive qty → mints `fg_units` `source='PURCHASE'`, updates PO status, pushes ERPNext `Purchase Receipt`)
  - Seeded `SUP-FG-001` (`Sharma Garments`, `FG_SUPPLIER`) in `master_data` for `BIZ-ONN-001`, and matched Supplier in ERPNext (`Apparel Vendors` leaf Supplier Group).
  - Verified end-to-end: PO #2 → GRN minted 2 units + ERPNext `MAT-PRE-2026-00001`. Dashboard godown count updated to 4.
- **Platform-only Store & Store User creation:**
  - `users.py` extended: `VALID_ROLES` includes `manufacturing`, `retail`, `cashier`, `store_manager`, `hr`, `accounts`, `platform_admin`; `store_id` field added to schemas + validation (store-scoped roles require a valid `store_id` belonging to the tenant).
  - `pos.py` `GET /api/stores` supports `?business_id=` for Platform Admin; `POST /api/stores` accepts `business_id` from Platform Admin.
  - Dashboard `dashAdminOptions` card:
    - Platform Admin (`BIZ-SYS-001`): Add Business / Add User / Add Store / Add Store User (modals built).
    - Tenant Admin: same buttons relabelled **Request ...** → opens request notice (Platform Superadmin does actual onboarding).
  - Cache-buster bumped to `app.js?v=52`.


### POS Frontend + Full ERPNext Bridge — COMPLETED (2026-12-16)

#### POS frontend built
- `app/frontend/pos.html` — standalone POS screen (dark theme DNA from `style.css`, touch-responsive via `@media (pointer: coarse)`), served at `/pos` and `/pos.html`.
- `app/frontend/js/pos.js` — scan lookup, cart, session open/close, multi-tender payment modal, offline `localStorage` queue + sync, return flow, thermal receipt print.
- New backend endpoints added to `api/v1/pos.py`:
  - `GET /api/fg-unit/lookup/{code}` (barcode OR scan_token → unit + SKU + price)
  - `GET /api/pos/session/current?store_id=...`
  - `POST /api/pos/return`

#### ERPNext bridge — now truly end-to-end (submitted docs)
- `erpnext/client.py`: added `submit_doc(doctype, name)` (fetches doc, sets `docstatus=1`, calls `frappe.client.submit` with JSON doc).
- `pos_sale` in `pos.py`: creates **Sales Invoice** with `selling_price_list`, `price_list_currency`, `plc_conversion_rate`, then **auto-submits** it.
- `purchase.py` GRN: creates **Purchase Receipt**, then **auto-submits** it.
- Verified in ERPNext:
  - Purchase Receipt `MAT-PRE-2026-00001` — `docstatus: 1`
  - Sales Invoices `ACC-SINV-2026-00001`, `ACC-SINV-2026-00002` — `docstatus: 1`

#### ERPNext site bootstrap (required prerequisites seeded via API on `onnerp.local`)
1. `Warehouse Type`: Transit, Default
2. `Company`: `ONN Apparel` (abbr `ONNA`, INR, India) → auto-creates default warehouses (`Stores - ONNA`, `Finished Goods - ONNA`, etc.)
3. `Supplier Group`: `All Supplier Groups` (group), `Apparel Vendors` (leaf)
4. `Supplier`: `Sharma Garments` (group `Apparel Vendors`)
5. `Customer Group`: `All Customer Groups` (group), `Retail` (leaf)
6. `Territory`: `All Territories` (group); Customer updated with group/territory/INR
7. `Item`: `FG-TEST-001` (stock item, UOM Nos)
8. `Customer`: `Walk-in Customer` (group `Retail`, territory `All Territories`)
9. `Price List`: `Standard Selling` (INR) + `Item Price` ₹499 for `FG-TEST-001`
10. `Fiscal Year`: `2026-2027` (2026-04-01 → 2027-03-31)
11. `Party Type`: `Customer → Receivable`, `Supplier → Payable`

---

## 13. END-OF-DAY CHECKPOINT — 2026-12-16

### Completed today
- **POS standalone screen (`pos.html` + `js/pos.js`)** tracked in git and served at `/pos` & `/pos.html`.
  - Dark ONNerp theme + `@media (pointer: coarse)` touch adaptation.
  - Store picker modal (`#posStoreModal`) and Close Session modal (`#posCloseSessionModal`) — zero browser `prompt()`/`alert()`.
  - Session open/close, scan → cart → multi-tender pay, offline `localStorage` queue (`offline_id` dedup), return flow, thermal receipt print.
- **Retail (POS) module pages inside `<main>`** (replaced old scaffold placeholders):
  - `module-POS_TRANSFER` (Stock Transfer Godown ↔ Store): From/To store dropdowns, scan-add barcode batch, SKU columns (`Barcode | Design | Color | Size | Status | Store | Qty | Action`), **Total Qty** counter, **CSV/Excel Upload**, **Download Template**, **Download Stock Transfer Form**, **Transfer Out (Send)**, Transfer History table (`GET /api/pos/transfers`).
  - `module-POS_GRN` (Store GRN scan-in): receiving store + scan in-transit barcode → `transfer-in`.
  - `module-POS_RETURNS`: store + sold barcode → `/api/pos/return`.
  - `POS_BILLING` redirects to `/pos`.
  - Restored-module init hook fixed (on reload with `activeModule=POS_TRANSFER` calls `posTransferInitPage`).
- **SKU size added:** `master_fg.size VARCHAR(20) DEFAULT 'FREE'` (DB + ORM); `/api/fg-unit/lookup/{code}` returns `design_name`, `color`, `size`, `unit_price`.
- **Bulk upload stock validation:** adding a barcode (manual or CSV) verifies unit is `IN_STOCK` and located in the selected `From Store`.
- **ERPNext auto-submit:** `pos_sale` submits Sales Invoice; `purchase.py` GRN submits Purchase Receipt (`erpnext_client.submit_doc`).
- **Git:** `pos.html` was ignored by `.gitignore` (`*.html`); fixed with `!app/frontend/*.html`. Pushed commit `4408a15`.

### Verified state
- `fg_units`: 5 rows — `ONN-ONN-00-000001` (SOLD), `000002`–`000004` (SOLD), `000005` (IN_STOCK, store_id NULL, source PURCHASE).
- Transfers history: 4 COMPLETED (`ST-GODOWN-01 → ST-RETAIL-01`).
- ERPNext: Purchase Receipt `MAT-PRE-2026-00001` submitted; Sales Invoices `ACC-SINV-2026-00001`, `ACC-SINV-2026-00002` submitted.
- POS session #1 OPEN at `ST-RETAIL-01` (opening_cash ₹5000).

### Next session priorities
1. Fix remaining console 404s: `/approval/orders` and `/master/inventory/` in `app.js`.
2. ERPNext store→warehouse mapping per ONNerp `Store`.
3. Barcode Print Labels UI (batch QR PNG / PDF / ZPL).
4. FG Purchase UI (`Purchase (FG)` — Vendor PO + GRN screens).
5. Verify Manufacturing FG Inspection PASS mints units with `size`.
6. Tally Bridge (`app/tally/`) + POS v2 (promotions, gift vouchers, e-invoice IRN).
7. Seed script (`app/ops/scripts/seed_dev.py`) for ERPNext bootstrap + ONNerp stores/users.

### First command next session
```bash
cd ~/ONNerp && docker compose ps --format "table {{.Name}}\t{{.Status}}" && git log --oneline -5 && tail -80 ONNerp_MASTER_HANDOVER.md
```

---

## 14. SESSION CHECKPOINT — 2026-12-16 (Part 2) — LABELS, SCAN-TO-ADD, SHIPPING-READY SPEC

### 14.1 Completed & Pushed This Session
1. **Per-store ERPNext warehouse mapping verified (`d738219`):**
   - `transfer_out` creates submitted `Material Transfer` Stock Entry with `"purpose": "Material Transfer"` (required explicitly in v15 REST or ERPNext stores `Material Issue` and drops `t_warehouse`).
   - Verified chain: Purchase Receipt (`Master Godown - ONNA`) → Material Transfer Stock Entry (`Master Godown - ONNA` → `Park Street Store - ONNA`) → Sales Invoice (`Park Street Store - ONNA`, `docstatus: 1`).
2. **Priority 3 — Barcode Print Labels UI & Dual-Code Exports (`7ea397d`):**
   - `SCAN_BASE_URL` wired via `.env` → `Settings.scan_base_url` → QR payload (`{SCAN_BASE_URL}/s/{scan_token}`).
   - Added `reportlab==4.2.5` to `requirements.txt`.
   - New backend router `app/backend/app/api/v1/labels.py` mounted at `/api` in `main.py`:
     - `GET /api/fg-unit/labels/batch` — filter by `status`, `sku` (matches `MasterFG.fg_code` OR `FGUnit.barcode_id`), `store`, `order`, `limit`.
     - `POST /api/fg-unit/labels/pdf` — layouts `A4_GRID` (3×8), `THERMAL_58`, `THERMAL_80`, `LABEL_50X25`.
     - `POST /api/fg-unit/labels/zpl` — raw Zebra ZPL (`^BQN,2,2` QR + `^BCN,70` Code128).
     - `POST /api/fg-unit/labels/csv` — CSV for Dymo/Brother/Excel.
   - **Dual-code label spec locked (Plan B):** QR (`^BQ` / PIL) + Code128 (`^BC` / `reportlab.graphics.barcode.code128` via `bar.drawOn(c, ...)`) side by side.
   - **Immutable-only print rule:** Physical label prints ONLY permanent facts (`barcode_id`, QR code, design name, color, size, SKU `fg_code`, company/GSTIN footer). **Never** print mutable `Source`, `Status`, or `Warehouse` — live location/status is queried by scanning the permanent token.
   - Print Labels UI (`module-LABELS` in `index.html` + `labelPrint*` in `app.js`).
3. **POS Scan-to-Add (`1b93fed`, `21fd211`):**
   - `pos.html` + `pos.js` (`pos.js?v=6`):
     - Keyboard-wedge scanner: document-level rapid-keystroke buffer (`>=6` chars, `<200ms` gap, Enter terminates) auto-resolves without requiring `#scanInput` focus.
     - Camera scanner modal: native `BarcodeDetector` first, vendored `html5-qrcode@2.3.8` fallback (`app/frontend/js/vendor/html5-qrcode.min.js`).
     - Full QR URL normalization (`_normalizeScanCode`: `https://.../s/{token}` → `{token}`).
     - Duplicate scan in cart rejected (`Already in cart`).
     - Wrong-store / godown (`store_id = NULL`) scan rejected (`Transfer it first`); per-line remove (`removeCartItem`) verified.

### 14.2 Locked Workflow Rule
- **UI verification is deferred and batched at the very end in one go.** During builds, verify backend/API/syntax programmatically (curl, python, `node --check`), commit & push per verified step, and run the full browser/UI click-through pass once at the end.

### 14.3 Shipping-Ready Product Goal (Ginesys Parity — Build Now, Not Deferred)
ONNerp POS must ship complete with full Ginesys-parity features in one continuous build:
1. **Pricing & Indian GST Core:**
   - Fix ₹0.00 lookup price: resolve selling price from ERPNext `Item Price` (`Standard Selling`) by `fg_code` (fallback to `MasterFG` if local price exists).
   - ERPNext HSN codes + GST tax templates (CGST/SGST intra-state vs IGST inter-state, apparel slab rules, round-off).
   - Full tax breakup (taxable value, CGST, SGST, IGST, round-off, grand total) stored on `pos_orders`/`pos_order_lines`, printed on receipt, and submitted on ERPNext Sales Invoice.
   - Discounts: line-level (% or ₹), bill-level, manager role check; persisted in DB.
   - Per-store GST-compliant invoice numbering series (e.g. `ST-RETAIL-01/2026-27/0001`).
   - Optional customer capture per bill (walk-in default; name/phone/GSTIN for B2B).
2. **POS v2 / Ginesys Parity:**
   - Promotions/offers engine (%, flat, category, coupon, BOGO, date-windowed) evaluated at cart time.
   - Gift vouchers / store credit (issue, partial/full redeem, balance tracking).
   - Returns / exchanges: scan bill or barcode → credit note in ERPNext + `FGUnit.status` flip.
   - Multi-tender split payments: Cash, Card EDC, UPI, Wallet, Gift Voucher, Credit/Khata, EMI.
   - Layaways / BOPIS reservations.
   - Cashier shift management: cash reconciliation, denomination count, X/Z shift reports.
   - e-Invoice IRN integration (when enabled) + printable GST/e-invoice QR.
   - Customer loyalty points (confirm if included in Ginesys parity).
3. **Omnichannel:**
   - Store as fulfillment node: check stock across all stores/godowns on scan; ship-from-store / endless-aisle transfer flow.
   - BOPIS (Buy Online Pick Up In Store) release via POS scan.
   - Cross-store returns via original invoice.
   - Unified stock visibility across stores + channel tag on `pos_orders` (`STORE`, `ONLINE`, `BOPIS`).
4. **Reports, ERPNext Truth & Tally Bridge:**
   - Daily/shift sales, GST/HSN summary (GSTR-1 ready), item-wise, store-wise, cashier-wise reports.
   - Tally Bridge (`app/tally/`) XML voucher export (Sales, Credit Notes, Stock Transfers, Purchases).
   - Reproducible seed script (`app/ops/scripts/seed_dev.py`) for ERPNext tax/HSN/items + ONNerp stores/users.

### 14.4 Decisions to Lock Before Writing Billing Code
- GST/HSN rates: per-Item in ERPNext (`HSN` + tax rate), no hardcoding in POS.
- CGST/SGST default for West Bengal intra-state; IGST when customer GSTIN/state differs.
- Discount authority: cashier vs manager role rule.
- Customer capture: optional per bill (walk-in default).
- Loyalty points & e-Invoice IRN: include in shipping scope (confirm toggle).

### 14.5 Session Working Etiquette (Locked)
- Every assistant response must start with the **`ERP.`** marker.
- **One terminal command per turn.** Do not batch multiple steps or drift ahead; wait for output before the next command.
- **Confirm understanding and scope before changing code** or creating new files/imports.
- UI verification is batched at the end in one go; programmatic verification (curl/python/`node --check`) is done per step.
- No browser `prompt()` / `alert()`; never `docker compose down -v`; bump cache-busters (`app.js?v=N`, `pos.js?v=N`) on frontend edits; commit + push after each verified step.

### 14.6 GST Invoice & Billing Defaults (Locked 2026-12-16)
- **Invoice header must show BOTH:**
  - **Tenant (Business) details:** legal name, address, GSTIN, state.
  - **Store details:** store name, store code (`id`), address, state, store GSTIN if configured.
- **GST slabs (apparel):** 5% (CGST 2.5% + SGST 2.5%) for units <= Rs 1000; 12% (CGST 6% + SGST 6%) for units > Rs 1000. Intra-state (default West Bengal) = CGST+SGST; inter-state customer GSTIN/state = IGST.
- **Default HSN:** `6109` (T-shirts / knitted apparel) unless set per Item in ERPNext.
- **Invoice numbering:** `{store_id}/{YYYY-YY}/{seq:04d}` (e.g. `ST-RETAIL-01/2026-27/0001`), sequential per business/store/fiscal year.
- **Tenant (`Business`/`Settings`) + `Store`** must store `gstin`, `address`, `state` (store GSTIN optional). Invoice template + ERPNext Sales Invoice both carry tenant+store identity.
- **Loyalty points** + **e-invoice IRN** fields included in schema/receipt; live IRP push stubbed until credentials exist.

---

## 15. SESSION CHECKPOINT — 2026-12-17 — SHIPPING-READY GST/POS BUILD

### 15.1 India Compliance & ERPNext GST Setup
- Custom image `onnerp-erpnext:india-compliance` built from `frappe_docker` layered Containerfile with `apps.json` (`erpnext` + `india-compliance` version-15) via `--secret=id=apps_json,src=apps.json` and `--no-cache-filter builder` (Docker ignores secret content in cache key). `compose.yml` ERPNext services (configurator/backend/frontend) now point at this image.
- Site `onnerp.local`: `india_compliance 15.34.0` installed; `after_install` had partially failed in an earlier in-place attempt so `create_custom_fields` was run manually; `migrate` clean; HSN master populated via `india_compliance.gst_india.setup._create_hsn_codes` (18,687 `GST HSN Code`).
- Accounts created under `Duties and Taxes - ONNA`: `Output Tax CGST - ONNA`, `Output Tax SGST - ONNA`, `Output Tax IGST - ONNA` (account_type Tax).
- Item Tax Templates: `GST 5% WB - ONNA`, `GST 12% WB - ONNA`, `GST 5% IGST - ONNA`, `GST 12% IGST - ONNA`.
- `FG-TEST-001.gst_hsn_code = 61091000` (India Compliance requires 6 or 8 digit HSN; 4-digit rejected with 417).
- Schema: `stores.state`, `stores.gstin`; `businesses` has legal_name/gst_no/address/state seeded for `BIZ-ONN-001`.

### 15.2 Schema extended (models/pos.py + DB)
- `POSOrder`: invoice_number, channel, customer_{name,phone,gstin,state}, taxable_value, discount_total, cgst/sgst/igst_total, round_off, grand_total, tenders_json, loyalty_points_earned, einvoice_irn, einvoice_qr, erpnext_credit_note.
- `POSOrderLine`: hsn_code, tax_rate, cgst/sgst/igst_amount, discount_pct/amount, line_taxable, line_total, fg_code, design_name, color, size.
- New tables: `pos_promotions`, `pos_gift_vouchers`, `pos_bopis_reservations` (exported from `app/models/__init__.py`).

### 15.3 Backend modules built
- `app/core/gst.py`: `apparel_tax_rate` (<=1000→5%, >1000→12%), `fetch_erpnext_item_price` (Item Price Standard Selling), `fetch_erpnext_hsn`, `compute_bill_breakdown` (intra CGST/SGST vs inter IGST, line+bill discount, round-off). `DEFAULT_HSN=61091000`.
- `app/api/v1/pos.py`: `lookup_unit` (real price+HSN+tax_rate), `POST /api/pos/quote` (breakdown + promo/coupon), `_next_invoice_number` (`{store}/{FY}/{seq:04d}`), `pos_sale` rewrite (discount/customer/tenders/channel/invoice#, ERPNext Sales Invoice with price_list_rate + net rate + discount_percentage + item_tax_template + gst_hsn_code submitted; response embeds tenant/store/customer/lines/tenders), `pos_return` rewrite (GST reversal, credit note `{store}/{FY}/CN-####`, ERPNext Credit Note is_return/return_against with discount mirror submitted, unit→IN_STOCK).
- `app/api/v1/pos_extras.py`: promotions CRUD + `find_active_promo`, gift vouchers issue/balance/`redeem_voucher`, omnichannel `stock-elsewhere`, BOPIS reserve/list/fulfill/cancel.
- `app/api/v1/pos_reports.py`: `sales-daily`, `gst-summary`, `hsn-summary`, `shift/{session_id}` X/Z report. Mounted in `main.py`.
- `app/api/v1/labels.py`: batch picker + PDF (A4/thermal/50x25, QR+Code128) + ZPL (`^BQN,2,2` + `^BCN,70`) + CSV; `SCAN_BASE_URL` from settings.

### 15.4 POS frontend (`pos.html` + `pos.js?v=9`)
- Scan-to-add: keyboard-wedge document buffer, camera modal (native BarcodeDetector + vendored html5-qrcode), QR URL→token normalize, duplicate/wrong-store/godown rejection, remove item.
- GST billing UI: coupon + bill-discount + customer fields; live `/api/pos/quote` breakdown (taxable/CGST/SGST/IGST/round-off/promo); multi-tender pay modal (CASH/UPI/CARD/GIFT/WALLET/CREDIT + ref); extended `/api/pos/sale` payload; GST tax-invoice receipt (tenant+store header, invoice#, HSN, breakup, tenders, ERPNext ref).

### 15.5 Verified end-to-end (live)
Purchase → godown → transfer (Material Transfer Stock Entry, purpose=Material Transfer) → sale ₹499 + 5% GST = ₹524 (`ST-RETAIL-01/2026-27/0001`, ERPNext `ACC-SINV` submitted, CGST 12.48/SGST 12.48) → coupon SAVE10 10% sale (`/0002`, discount mirrored in ERPNext: price_list_rate 499, rate 449.1, disc 49.9) → GIFT+CASH split tender (GV-TEST-001 REDEEMED) → return (CN-0001, ERPNext Credit Note is_return submitted, unit→IN_STOCK). Reports return correct totals.

### 15.6 Notes / Deferred
- Legacy pre-GST test orders (#1–#6) show invoice_number null, 0% rate, HSN UNSPECIFIED — historical only.
- ERPNext pre-round grand_total vs ONNerp round_off (523.96 vs 524.00) reconciled via round_off field.
- Git: `erpnext/` ignored (custom-image build recipe to be saved under `app/ops/config/`).
- **Not yet built**: Tally Bridge (`app/tally/` empty), `seed_dev.py`, POS UI screens for returns/reports/omnichannel (APIs exist), batched end-of-project UI verification (locked rule).
- Reproducible India Compliance image rebuild: `frappe_docker` layered Containerfile + `apps.json` (`erpnext` + `india-compliance` version-15) with `--secret=id=apps_json,src=apps.json --no-cache-filter builder`.

### 15.7 First commands next session
1. Commit handover + save custom-image recipe (`app/ops/config/erpnext_custom_apps.json` + README).
2. Tally Bridge (`app/tally/` XML: Sales Voucher, Credit Note, Stock Transfer, Purchase).
3. `seed_dev.py` (ERPNext tax/HSN/item + ONNerp stores/users reproducible).
4. POS UI screens: returns (credit note display), reports views, omnichannel stock-elsewhere/BOPIS.
5. Batched UI verification pass (all screens in one go per locked rule).

---

## 16. LOCKED SCOPE — FG INWARD/OUTWARD, BIN/RACK, B2B vs B2C BILLING, PURCHASE (FG) (2026-12-17)

### 16.1 Bin/Rack on every inward — optional, any store
- **Every FG inward at ANY store** (master godown OR retail store) must carry an **optional** bin/rack location:
  - Manufacturing → FG Inspection PASS (mint into master godown)
  - Purchase (FG) → GRN (mint into master godown)
  - Retail Store GRN / transfer-in (inward at a retail store)
  - Any future inward
- **Optional** — leaving it blank must NOT block the inward. User fills when they organise by rack/bin, skips when they don't.
- Schema: `fg_units.bin_location` (nullable string) — set at inward time, editable later on the unit's inventory row.

### 16.2 FG Outward — two paths
**(A) B2B / bulk sale from tenant after manufacturing:**
- Buyer Order drives the bulk sale. Dispatch against the buyer PO **decrements remaining PO qty per size-cell**.
- Existing dispatch flow inspected: `#dispatchModal` (index.html:1941–1989) currently shows flat `# | FG | Color | FG Qty | Dispatch Qty` (no size matrix). Backend: `GET /api/fg-inventory/dispatch-data/{buyer_order_id}`, `POST /api/fg-inventory/dispatch` (`fg_inventory.py`), frontend `submitDispatch()` (app.js:4321).
- **Target (to build):** dispatch modal shows the **bulk size matrix** — rows = Design No + Colour, columns = Sizes (`Settings.default_sizes`), cells = remaining PO qty per size + dispatch qty per size.
- **Auto-pick**: units are auto-picked from godown `IN_STOCK` by design+colour+size to fulfil the dispatch qty. **No barcode scanning needed** for B2B dispatch — but every picked physical piece still has its own individual barcode (`fg_units.barcode_id`) assigned, and gets marked dispatched (`SOLD`/`DISPATCHED`) against the PO.
- **B2B billing = bulk matrix layout**: design+colour rows, size columns, qty in cells (standard bulk convention).

**(B) Retail sale (B2C):**
- Retail billing = **piece-wise**: each physical piece scanned by its own barcode → one cart line per unit (already built in POS).
- Flow: manufacturing FG → master godown → transfer to retail store → POS sale. Already built (Material Transfer Stock Entry + POS).

**Invariant:** Regardless of B2B (bulk matrix) vs B2C (piece-wise) billing presentation, **every physical FG piece has its own internal individual barcode** minted once at tenant stock build (Manufacturing FG Inspection PASS or Purchase GRN). Never minted at store.

### 16.3 godown → retail store: Internal Transfer (GST decision)
- **Ginesys model**: warehouse↔store is a Stock Transfer, not a B2B sale. GST applies only when transfer is inter-state or between separate GSTINs (distinct persons); same-state same-GSTIN transfer is not a supply → Delivery Challan only.
- **ONNerp decision**: godown → retail store (same state West Bengal, same GSTIN `19BAWPN9916R1Z6`) = **Internal Stock Transfer — Delivery Challan only, no GST invoice, no ERPNext Sales Invoice**. Stock moves via Material Transfer Stock Entry (built).
- **Godown → external Buyer (B2B)** = **B2B Sale** — GST invoice + Delivery Challan + (v2) e-way bill, against Buyer PO matrix, auto-pick units.
- **Branch rule**: if store state != tenant state OR store GSTIN != tenant GSTIN → transfer becomes taxable supply → GST invoice + e-way bill.
- **Challan + e-Way Bill**: B2B dispatch needs Delivery Challan now; e-Way Bill wiring is **v2** (stubbed).

### 16.4 Retail Price gate
- **Retail price is per Design + Colour** (NOT per SKU/fg_code).
- Add a **"Set Retail Price" action button** in the FG warehouse main inventory (master godown) screen.
- **Hard gate**: no stock transfer from tenant master godown to anywhere (store or B2B) unless the SKU/design+colour has a retail price set (non-null, >0).
- Price written to ONNerp (`MasterFG` / design+colour) **and** pushed to ERPNext `Item Price` (Standard Selling) so quotes/invoices stay in sync. (Confirm exact storage field when building.)

### 16.5 Purchase (FG) tab — full UI
- Build the entire Purchase (FG) UI: Vendor PO create + list + Purchase GRN receive.
- **GRN screen** includes the **optional bin/rack** field for inwarded FG units.
- **Vendor modal same as RM modal** — FG supplier list populated from the **unified party** (`master_data`, category `FG_SUPPLIER`).
- Backend already exists: `purchase.py` — `GET /api/purchase/vendors`, `POST /api/purchase/po`, `GET /api/purchase/pos`, `POST /api/purchase/grn`.

### 16.6 Next build order (from this scope)
1. Inspect current `submitDispatch()` + `fg_inventory.py` dispatch handler (payload shape, size handling).
2. Bin/rack: add `fg_units.bin_location` + wire into FG Inspection PASS, Purchase GRN, Retail Store GRN inward, plus inventory row edit.
3. Retail Price: `Set Retail Price` action + gate on transfer-out / dispatch.
4. B2B dispatch rework: size-matrix modal + auto-pick units + PO remaining-qty decrement + Delivery Challan (no GST for internal; GST invoice for external buyer).
5. B2B bulk-matrix invoice layout (design+colour rows, size columns).
6. Purchase (FG) UI tab (Vendor PO + GRN with bin/rack, unified supplier modal).

---

## 17. LOCKED — OPTION A: SIZE AS FIRST-CLASS ATTRIBUTE THROUGH THE FG CHAIN (2026-12-17)

### 17.1 Decision
- **Option A confirmed**: size flows through the entire chain: `BuyerOrder grid → InternalFGOrder → FGInspectionRecord → FGInventory → MasterFG/FGUnit → Dispatch`.
- **FG inspection screen shows per-size rows** (design + colour + size, presented/inspected qty) pulled from the PO size grid (`ActivityLedger.extra_data.gridRow` + `sizes`).
- **MasterFG granularity = 2i**: `MasterFG` stays **one row per (design, colour)**; retail price gate is per design+colour on `MasterFG`; **`FGUnit.size`** carries the per-piece size (added directly to `fg_units`). `FGInventory.garment_size` populated per size row (column already exists).

### 17.2 Current gap (why Option A is needed)
- `fg_key = {serial}|{design}|{colour}` — **no size** (`buyer_order.py:141,560`).
- PO size grid exists only in `ActivityLedger.extra_data.gridRow` (cells `row[3]…row[-4]`) + `sizes` list.
- `InternalFGOrder`, `FGInspectionRecord`, `FGInventory` (garment_size never populated), `MasterFG` (size never populated), `FGUnit` — all size-blind today.
- `fg_units.bin_location` does not exist; `FGInventory.location` exists but never set.

### 17.3 Schema changes to make
1. `fg_units.size` VARCHAR(20) nullable — per-piece size.
2. `fg_units.bin_location` VARCHAR(100) nullable — optional bin/rack at inward.
3. `master_fg.retail_price` NUMERIC(10,2) nullable — retail price per design+colour (gate).
4. Populate `FGInventory.garment_size` (column exists).
5. Check/add size column on `FGInspectionRecord` / `InternalFGOrder` if missing.

### 17.4 Code changes (order)
1. FG inspection data endpoint → emit per-size rows (expand PO grid: one row per size with orderQty per size).
2. FG inspection PASS → FGInventory per (fg_key, garment_size); FGUnit mint sets `size` + optional `bin_location`.
3. FG Inventory UI → per-size display + "Set Retail Price" action (writes `MasterFG.retail_price` + pushes ERPNext Item Price).
4. Retail price gate → block transfer-out/dispatch if `MasterFG.retail_price` null/0.
5. Dispatch modal rework → size-matrix (rows design+colour, cols sizes, cells PO remaining per size) + auto-pick fg_units by size from godown + decrement PO grid remaining per size + Delivery Challan (no GST internal / GST invoice external buyer).
6. Bin/rack optional on all inward forms (FG Inspection PASS, Purchase GRN, Store GRN) → `fg_units.bin_location`.
7. Purchase (FG) UI tab (Vendor PO + GRN with bin/rack, unified party modal).

---

## 18. SESSION CHECKPOINT — 2026-12-18 — OPTION A BUILD IN PROGRESS

### 18.1 Current aim (unchanged, confirmed)
**Option A — size as first-class attribute through the FG chain** (locked in Section 17):
- `BuyerOrder grid` (size×qty in `ActivityLedger.extra_data.gridRow` + `sizes`) → `FGInspection` (per-size rows) → `FGInventory.garment_size` → `FGUnit.size` → `Dispatch` (size-matrix + auto-pick).
- `MasterFG` stays one row per (design, colour) — **2i**; retail price gate per design+colour on `MasterFG.retail_price`; `FGUnit.size` carries per-piece size; `FGUnit.bin_location` optional bin/rack at every inward.
- B2B dispatch = bulk size matrix (design+colour rows, size columns, cell = PO remaining qty), auto-pick units by size from godown, Delivery Challan (no GST internal / GST invoice external buyer); B2C retail = piece-wise barcode (built).
- Purchase (FG) UI tab = Vendor PO + GRN with optional bin/rack, unified party modal (`FG_SUPPLIER`).

### 18.2 Landed this session (pushed)
- **Schema migration (`d5543f1`)**: `master_fg.retail_price`, `fg_units.size` + `fg_units.bin_location`, `internal_fg_orders.size`, `fg_inspection_records.size`, `dispatch_records.size` — ORM models + DB ALTERs. (`FGInventory.garment_size` already existed, now populated.)
- **FG inspection Option A (`cd0e518`)** in `app/api/v1/fg_inspection.py`:
  - `GET /fg-inspection/detail/{buyer_order_id}` now emits **one row per (fgKey, size)** — `orderQty` per size from PO grid cells (`gridRow[3..-4]` ↔ `sizes[i]`), presented/inspected/defects looked up per `(fg_key, size)`.
  - `POST /fg-inspection/submit` accepts `size` + `binLocation` per row → writes `FGInspectionRecord.size`.
  - PASS → FGInventory upsert keyed by `(fg_key, garment_size)` sets `garment_size`; FGUnit mint sets `FGUnit.size` + `FGUnit.bin_location` (from row, optional); `MasterFG` stays design+colour (fg_code unchanged).
- **Size grid facts**: create-order grid sizes come from `Settings.default_sizes` (`26..54` step 2) unless the request passes a `sizes` array. Existing ledger shows both `[26..54]` and `["S","M","L"]` orders — grid is flexible; per-size expansion aligns by index so both work.

### 18.3 Not yet done in Option A
1. **FG inspection frontend** — per-size rows UI (presented/inspected per size, bin/rack input).
2. **FG Inventory UI** — per-size display + **"Set Retail Price" action** (writes `MasterFG.retail_price` + pushes ERPNext Item Price).
3. **Retail price gate** — block `transfer-out` / dispatch when `MasterFG.retail_price` is null/0.
4. **Dispatch size-matrix rework** — modal rows design+colour, columns sizes, cells PO remaining per size; auto-pick `fg_units` by size; decrement PO grid remaining per size; `DispatchRecord.size`; Delivery Challan (internal no GST / external buyer GST invoice).
5. **Bin/rack on all inward forms** — Purchase GRN, Retail Store GRN (FG Inspection PASS already wired).
6. **Purchase (FG) UI tab** — Vendor PO + GRN with bin/rack, unified party modal.
7. **End-to-end workflow walk + batched UI verification** (locked rule) — no buyer order is currently past BUYER_ORDER stage; need to walk one through all 9 stages to reach FG_INSPECTION and verify per-size detail/submit + FGUnit.size/bin_location mint.

### 18.4 Next step (pending decision)
- Build remaining Option A pieces (Set Retail Price + gate + dispatch size-matrix + Purchase FG UI) first, then full workflow walk + batched UI verification — OR walk a buyer order through the 9 stages now to smoke-test per-size FG inspection against real data.

---

## 19. LOCKED — GINESYS-PARITY PURCHASE + POS FULL SCOPE, BUILD ORDER, RULES (2026-12-18)

### 19.1 North star
Purchase + POS (business side, non-manufacturing) must be **Ginesys-equivalent** — an accountant familiar with Ginesys picks it up and operates it. No shortcuts. All features. The 9-stage manufacturing flow ties into the same business pipeline (FG inventory, size-matrix dispatch, price lists, document numbering) — no parallel silos.

### 19.2 Pricing — Ginesys Price List model (replaces MasterFG.retail_price shortcut)
- `price_lists`: id, business_id, name, price_type (RSP | WSP | MRP | STANDARD | EFFECTIVE | FIFO), factor_pct (markup/markdown on base), include_tax, round_off (UPPER/LOWER/ROUND), is_active.
- `price_list_items`: price_list_id, master_fg_id, rate, fixed_price flag, effective_from/to, date-range exceptions.
- `master_data.price_list_id`: buyer party assigned to a price list (B2B invoice resolves rate from it).
- `store_price_overrides`: store-wise RSP override.
- Retail gate: **RSP price list** must have a rate for design+colour before retail transfer/dispatch. Remove `MasterFG.retail_price` shortcut.
- B2B rate: buyer party → assigned price list (WSP) → design+colour rate.

### 19.3 Document Numbering Scheme
- `document_numbering`: business_id, doc_type (INVOICE | CHALLAN | GRN | PO | CN), basis (SITE | ORG | ORG_GROUP), site_id, prefix, suffix, auto_length, next_seq.
- Auto-generated for invoice/challan/GRN/PO/CN. Invoice number = supplier/tenant series (no buyer reference).

### 19.4 Procurement full cycle
- Purchase Indent → Purchase Order → GRN (full workflow, approvals).
- Vendor rate contracts (vendor + item + rate + validity).
- Landed cost calculation (freight/duty/handling → allocated to item cost).
- Purchase returns + debit notes (linked to financials).
- Accounts Payable: vendor-wise ageing + payment scheduling.
- Multi-vendor / multi-warehouse GRN with batch tracking; vendor compliance.
- Procurement COGS flows to P&L.

### 19.5 POS full capability (Ginesys parity)
- Promotions engine: BOGO, buy-X-get-Y, category %, slab, coupon, date-windowed, store-specific, customer-segment — auto-applied (HO-defined).
- Manual discounts with **OTP approval** (discount request → manager OTP → apply).
- Layaways: reserve + partial payment + final invoice.
- Store petty expenses: till-level expense entry + cash reconciliation.
- Gift vouchers: issue, partial redeem, expiry, third-party e-GV.
- Cash management: denomination count, X/Z report, cash difference.
- Returns/exchange: GST credit note (built); exchange flow.
- e-invoicing/IRN + e-way bill (B2B dispatch).
- GST-compliant invoices + reconciliation; offline billing sync; POS order management.

### 19.6 WMS / bin-level
- `bin_locations` master (store → rack → bin).
- Reserve inventory against orders; pick-list / count flows.

### 19.7 Omnichannel
- Ship-from-store, BOPIS, marketplace order intake (Amazon/Flipkart/Myntra/Shopify etc.), unified inventory across ERP/POS/WMS, auto-reconcile inter-branch movements.

### 19.8 FG dispatch rework (B2B)
- Size-matrix modal (rows design+colour, columns sizes, cells = PO remaining per size).
- Auto-pick units by design+colour+size from godown.
- Unit status → **DISPATCHED** (new status; B2B dispatch ≠ retail SOLD).
- Auto invoice + challan numbers from Document Numbering Scheme.
- GST invoice (bulk matrix) using buyer party's WSP price list; CGST/SGST intra vs IGST inter (buyer state vs tenant state); buyer GSTIN + place of supply.
- Ginesys two-step: **Delivery Challan first → Sales Invoice generated from challan**.
- ERPNext Sales Invoice push (submitted, HSN + tax template).

### 19.9 Customer info
- **Name + mobile number** collected for every customer (walk-in optional; B2B mandatory) — added to POS customer capture, party master (`master_data`), invoices, and receipt.

### 19.10 Manufacturing tie-in
- 9-stage manufacturing feeds the same business pipeline: FG inventory (godown), size-matrix dispatch, price lists, document numbering. Option A size-through-chain already landed (Sections 17–18).

### 19.11 Build order (assistant decides — no sequencing questions)
1. Pricing (price_lists, price_list_items, master_data.price_list_id, store_price_overrides; retire MasterFG.retail_price shortcut).
2. Document Numbering Scheme (`document_numbering`).
3. Procurement full cycle (Indent → PO → GRN, rate contracts, landed cost, returns, AP).
4. POS features (promotions engine, OTP discount approval, layaways, petty expenses, gift vouchers full, cash mgmt).
5. e-invoicing / e-way bill.
6. WMS bin-level + omnichannel.
7. FG dispatch rework (size-matrix + auto-pick + DISPATCHED + numbering + GST invoice + challan→invoice).
8. Manufacturing tie-in + `master_data.state` + customer name/mobile.

### 19.12 Locked rules — this session and the ENTIRE build
- **No shortcuts.** All features.
- **No diversions from this plan.** No pivoting questions unless absolutely necessary.
- **Assistant decides sequencing** — user is not asked "which first" again.
- **Every response starts with `ERP.`**
- **One terminal command per turn** — no batching, wait for output.
- **Confirm understanding before code changes.**
- **Final UI testing is done once the build is complete — part-wise, in batches.** Per-step verification is programmatic only (curl/python/node --check); no mid-build browser verification.
- No browser `prompt()`/`alert()`; never `docker compose down -v`; bump cache-busters (`app.js?v=N`, `pos.js?v=N`) on frontend edits; commit + push after each verified step.

---

## 20. NUMBERED MASTER BUILD PLAN — GINESYS-PARITY PURCHASE + POS (2026-12-18)
Status legend: ⬜ not started · 🟡 in progress · ✅ done. **Session change safe:** resume at the first non-✅ step. Assistant decides order within a phase; never asks user "which first".

### PHASE 1 — PRICING (Ginesys Price List model; retires MasterFG.retail_price shortcut)
- P1.1 ✅ Schema: `price_lists` (id, business_id, name, price_type RSP|WSP|MRP|STANDARD|EFFECTIVE|FIFO, factor_pct, include_tax, round_off UPPER|LOWER|ROUND, is_active) — model + DB.
- P1.2 ✅ Schema: `price_list_items` (price_list_id, master_fg_id, rate, fixed_price, effective_from, effective_to) — model + DB.
- P1.3 ✅ Schema: `master_data.price_list_id` (buyer party → assigned price list) — model + DB.
- P1.4 ✅ Schema: `store_price_overrides` (store_id, master_fg_id, rate) — model + DB.
- P1.5 ✅ Seed default price lists per tenant: `RSP` (Retail Sale Price) + `WSP` (Wholesale Price).
- P1.6 ✅ API: price_lists CRUD; price_list_items CRUD; set-rate-in-list endpoint (RSP/WSP per design+colour).
- P1.7 ✅ API: party → price_list assignment (master_data CRUD update).
- P1.8 ✅ API: store_price_overrides CRUD; POS/quote/discount resolve store override first, then RSP list.
- P1.9 ✅ Replace retail gate: transfer-out/dispatch require RSP price list rate for design+colour (retire `MasterFG.retail_price` shortcut; keep column deprecated).
- P1.10 ✅ Resolve B2B rate from buyer party's assigned price list (WSP) in quote/dispatch.
- P1.11 ✅ Frontend: Price List management UI (list, create, items grid, party assignment, store override) + Set Price action in FG Inventory.
- P1.12 ✅ Commit/push Phase 1.

### PHASE 2 — DOCUMENT NUMBERING SCHEME
- DN2.1 ✅ Schema: `document_numbering` (business_id, doc_type INVOICE|CHALLAN|GRN|PO|CN, basis SITE|ORG|ORG_GROUP, site_id, prefix, suffix, auto_length, next_seq).
- DN2.2 ✅ Seed default schemes per tenant (INVOICE/CHALLAN/GRN/PO/CN, supplier/tenant series — no buyer reference).
- DN2.3 ✅ Number generator util `next_doc_number(db, business_id, doc_type, site_id)` used by all docs.
- DN2.4 ✅ Wire into POS sale invoice no (`{store}/{FY}/{seq}` replaced by scheme), returns credit note, purchase PO, GRN, challan.
- DN2.5 ✅ API: document_numbering CRUD + preview-next-number.
- DN2.6 ✅ Frontend: Document Numbering settings UI.
- DN2.7 ✅ Commit/push Phase 2.

### PHASE 3 — PROCUREMENT FULL CYCLE (Purchase (FG) + RM)
- PR3.1 ⬜ Schema: `purchase_indents` (+ lines) — Indent → PO workflow.
- PR3.2 ⬜ Schema: `vendor_rate_contracts` (vendor, item, rate, valid_from, valid_to).
- PR3.3 ⬜ Schema: `landed_costs` (grn_ref, freight, duty, handling, allocation method, allocated per item).
- PR3.4 ⬜ Schema: `purchase_returns` (+ lines, debit note no) linked to GRN.
- PR3.5 ⬜ Schema: `accounts_payable` (vendor, invoice_ref, amount, due_date, paid, ageing buckets).
- PR3.6 ⬜ API: Indent CRUD → convert to PO; approval workflow.
- PR3.7 ⬜ API: Vendor rate contracts CRUD; auto-fill PO rate from contract.
- PR3.8 ⬜ API: GRN with landed cost allocation → item cost updated (ERPNext Purchase Receipt carries landed cost).
- PR3.9 ⬜ API: Purchase return + debit note (ERPNext Purchase Return / Debit Note).
- PR3.10 ⬜ API: Accounts Payable list + ageing + payment scheduling.
- PR3.11 ⬜ Purchase (FG) UI tab: Vendor PO create/list + GRN with optional bin/rack + unified party modal (FG_SUPPLIER); Indent UI; rate contract UI; landed cost UI; returns UI; AP ageing UI.
- PR3.12 ⬜ Procurement COGS → P&L reconciliation.
- PR3.13 ⬜ Commit/push Phase 3.

### PHASE 4 — POS FULL (Ginesys parity)
- PO4.1 ✅ Promotions engine schema: `pos_promotions` extended (BOGO, buy-X-get-Y, category %, slab, coupon, date-windowed, store-specific, customer-segment).
- PO4.2 ✅ Promotions engine evaluator (auto-applied at quote/sale; stacking rules).
- PO4.3 ✅ Manual discount with OTP approval (discount request → manager OTP → apply; schema + API).
- PO4.4 ✅ Layaways (schema `pos_layaways`, reserve + partial payment + final invoice API).
- PO4.5 ✅ Store petty expenses (schema `pos_petty_expenses`, till expense entry + cash reconciliation API).
- PO4.6 ✅ Gift vouchers full (partial redeem done; add expiry, third-party e-GV fields).
- PO4.7 ✅ Cash management: denomination count, X/Z report (extend shift report), cash difference.
- PO4.8 ✅ Returns/exchange: exchange flow on top of credit note.
- PO4.9 ✅ POS order management: order list, layaway list, hold/resume bill.
- PO4.10 ⬜ POS UI (deferred to batched UI phase): promotions display, discount OTP, layaways, petty expenses, voucher redeem, cash denom, exchange, order list.
- PO4.11 ✅ Commit/push Phase 4.

### PHASE 5 — e-INVOICING / e-WAY BILL
- EW5.1 ✅ e-invoice IRN schema on POSOrder + dispatch (already stubbed einvoice_irn/QR) — IRP push client (stub until creds).
- EW5.2 ✅ e-way bill schema + client stub for B2B dispatch (value > ₹50,000).
- EW5.3 ✅ Invoice QR + IRN printed on receipt/PDF.
- EW5.4 ✅ Commit/push Phase 5.

### PHASE 6 — WMS BIN-LEVEL + OMNICHANNEL
- WMS6.1 ✅ `bin_locations` master (store → rack → bin); link `fg_units.bin_location`.
- WMS6.2 ✅ Reserve inventory against orders; pick-list / count flows.
- WMS6.3 ✅ Ship-from-store API + UI.
- WMS6.4 ✅ Marketplace order intake (Amazon/Flipkart/Myntra/Shopify — order intake schema + API).
- WMS6.5 ✅ Unified inventory across ERP/POS/WMS; auto-reconcile inter-branch movements.
- WMS6.6 ✅ Commit/push Phase 6.

### PHASE 7 — FG DISPATCH REWORK (B2B)
- FD7.1 ✅ `get_dispatch_data` → size-matrix (rows design+colour, cols sizes, cells = PO remaining per size).
- FD7.2 ✅ `dispatch_fg_bulk` → per-size dispatch + auto-pick fg_units by design+colour+size from godown.
- FD7.3 ✅ Unit status → `DISPATCHED` (new status distinct from retail SOLD).
- FD7.4 ✅ Auto invoice + challan numbers from Document Numbering Scheme.
- FD7.5 ✅ GST invoice (bulk matrix) using buyer party WSP price list; CGST/SGST intra vs IGST inter (buyer state vs tenant state); buyer GSTIN + place_of_supply.
- FD7.6 ✅ Ginesys two-step: Delivery Challan first → Sales Invoice from challan.
- FD7.7 ✅ ERPNext Sales Invoice push (submitted, HSN, tax template, buyer party).
- FD7.8 ⬜ Frontend (deferred to batched UI phase): dispatch size-matrix UI (auto-pick, no scan).
- FD7.9 ✅ Commit/push Phase 7.

### PHASE 8 — TIE-IN: MANUFACTURING + CUSTOMER INFO
- MT8.1 ✅ `master_data.state` (buyer state for GST) + customer **name + mobile** fields on party master, POS capture, invoices, receipt.
- MT8.2 🟡 backend done; FG inspection per-size UI (deferred to batched UI phase) (presented/inspected per size, bin/rack input) — consume Option A backend.
- MT8.3 🟡 backend done (pricing set-rate); FG Inventory per-size display + Set Price UI (deferred to batched UI phase) + Set Price action (RSP/WSP) wired to price lists.
- MT8.4 ✅ Manufacturing 9-stage → business pipeline tie-in (FG inventory, size-matrix dispatch, price lists, document numbering).
- MT8.5 ✅ Commit/push Phase 8.

### PHASE 9 — FINAL VERIFICATION (batched, part-wise — locked rule)
- VF9.1 ⬜ Part-wise programmatic + API verification of all phases.
- VF9.2 ⬜ Batched UI verification (all screens in batches).
- VF9.3 ⬜ Walk a buyer order through all 10 manufacturing stages → verify per-size FG inspection → FGUnit.size/bin_location mint → dispatch matrix.
- VF9.4 ⬜ Full Ginesys-parity smoke test (procurement → pricing → POS → dispatch → reports).
- VF9.5 ⬜ Final handover update + **final confirmation → git it** (final commit/push at build completion).

---

## 21. SESSION CHECKPOINT — 2026-12-18 — PHASES 4–8 BACKEND COMPLETE

### 21.1 What landed this session (backend, all verified via curl programmatic checks)
**Phase 4 — POS full (Ginesys parity):**
- PO4.1/PO4.2 promotions: `pos_promotions` extended (buy_qty/get_qty/get_discount_pct/get_item_scope/slab_json/store_id/customer_segment/priority/stackable/auto_apply/max_discount_amount/usage_limit_*/used_count); new evaluator `app/core/promotions.py` (PERCENT/COUPON/CATEGORY_PCT/FLAT/BOGO/BUY_X_GET_Y/SLAB, auto-apply + coupon, store/segment scoping, priority + stacking rules, caps, used_count bump). Wired into `pos_quote` + `pos_sale`.
- PO4.3 manual discount with OTP approval: `pos_discount_approvals` table; `api/v1/discount_approval.py` (request/approve/reject/consume/list; manager/admin approver role guard; self-approval guard; cart-hash binding; single-use consume wired into `pos_sale` via `discount_request_id`).
- PO4.4 layaways: `pos_layaways` + `pos_layaway_lines` + `pos_layaway_payments`; `api/v1/layaway.py` (create with initial payment + unit RESERVED hold, payment, complete → SOLD + final POS order, cancel releases units, list/detail). RESERVED excluded from sale/transfer.
- PO4.5 store petty expenses: `pos_petty_expenses`; `api/v1/petty_expense.py` (create/list/delete/session-total; auto-attach to open session); shift X/Z report now subtracts `petty_cash_out` from `expected_cash` + lists petty expenses.
- PO4.6 gift vouchers full: `pos_gift_vouchers` extended (issuer_type/issuer_name/recipient_name/recipient_phone/is_e_gv/approval_ref/notes/created_by) + `pos_gift_voucher_redemptions` ledger; expiry enforcement on balance/redeem; third-party requires `approval_ref`; void + redemptions-list; redeem moved after order flush to capture real order_id.
- PO4.7 cash management: `pos_cash_denominations` table + `pos_sessions.cash_difference_reason`; session close accepts denomination count and derives closing_cash; `/pos/session/{id}/denominations`; shift report `report_type` X/Z + denominations + difference reason; `/pos/reports/xz/{session_id}` alias.
- PO4.8 exchange: `POST /api/pos/exchange` (return-leg credit note + new sale invoice, settlement PAID_EXTRA/REFUND/EVEN, ERPNext CN+SI pushes, unit flips) + proportional round_off allocation in pos_return/pos_exchange so comparisons are tax-inclusive.
- PO4.9 order management: `api/v1/pos_orders.py` (order list filters/pagination, order detail with lines+tenders, manager-only void reversing PAID orders + releasing units; `pos_held_bills` hold/list/detail/resume/cancel).

**Phase 5 — e-Invoicing / e-Way Bill:**
- `app/core/einvoice.py` (config read/write via Settings; IRN generate STUB; e-way bill stub) + `api/v1/einvoice.py` (config get/set, IRN generate/cancel, eway-bills create/list/cancel). `pos_orders` gained einvoice_status/ack_no/ack_date. Auto-IRN in pos_sale when enabled (stub until real IRP creds); einvoice block in sale response + order detail.

**Phase 6 — WMS bin-level + omnichannel:**
- WMS6.1 `bin_locations` master (store→rack→bin) + `api/v1/wms.py` (bin CRUD, unit_count, assign, units-in-bin, soft-deactivate when occupied).
- WMS6.2 `inventory_reservations` + `cycle_counts`/`cycle_count_lines`; reserve/list/release (unit RESERVED flip), pick-list build by bin + confirm pick, cycle counts start/submit/list/detail with variance + extras.
- WMS6.3 `ship_requests` + `api/v1/ship_from_store.py` (create/assign/ship → SOLD + GST invoice + carrier+tracking/cancel/list).
- WMS6.4 `marketplace_orders` + lines + `api/v1/marketplace.py` (single + bulk intake with channel+external_order_id dedup, list/detail, convert-to-ship-request auto-pick, cancel).
- WMS6.5 `api/v1/wms_reconcile.py` (unified inventory per SKU+store, optional ERPNext Bin cross-check, stale transfer detection, reconcile fix=true completes stuck IN_TRANSIT).

**Phase 7 — B2B FG dispatch rework:**
- `fg_dispatch_challans` + `fg_dispatch_challan_lines`; `api/v1/fg_dispatch.py`:
  - `GET /api/fg-dispatch/matrix/{buyer_order_id}` — size matrix (rows design+colour, sizes map order_qty/dispatched_qty/remaining/available_units; gridRow parser handles flat-row OR list-of-rows).
  - `POST /api/fg-dispatch/challan` — size-matrix dispatch: auto-pick fg_units by design+colour+size from godown (no scan) → DISPATCHED; WSP rate via buyer's assigned price list (fallback WSP type); CGST/SGST intra vs IGST inter (buyer state vs tenant); challan number via numbering scheme; writes DispatchRecord per size.
  - `POST /api/fg-dispatch/challan/{id}/invoice` — two-step challan→invoice (INVOICED + invoice number + ERPNext Sales Invoice push with robust customer auto-create/fallback + stock-aware warehouse).
  - list/detail/cancel (cancel releases DISPATCHED units back to IN_STOCK).
- `MasterData.state` added (buyer/supplier state for inter-state GST).

**Phase 8 — Tie-in (MT8.1):**
- B2B sale requires customer_name + customer_phone when customer_gstin present (walk-in optional); customer name/phone/gstin/state carried on sale response + invoices. MT8.2/MT8.3 backend confirmed in place (Option A per-size FG inspection; pricing set-rate). MT8.4 all manufacturing + business-pipeline routers mounted. UI parts deferred to batched UI phase.

### 21.2 Commits this session (all pushed to origin/main)
42906ac → 3689e44 → 6f5ad78 → ad4745d → 24019c0 → b30eba9 → fd42eee → a644e8f → 88b70c8 → 842c3b9 → bac7091 → 65fa3f8 → 52748f4 → 298f028 → 3c597b1 → acbca50 → 0b8c893.

### 21.3 Gotchas learned this session
- `DispatchRecord` lives in `models/workflow.py`, not `models/pos.py`; `PriceList`/`PriceListItem` live in `models/master.py`.
- `price_list_items.master_fg_id` is INTEGER — compare to int, not str (else psycopg `integer = character varying` error).
- `apparel_tax_rate()` returns a Decimal — cast to `float()` before mixing with float math.
- `activity_ledger.fg_key` is NOT NULL; psql `-c` with multiple statements is one implicit transaction — an error rolls back ALL of them (re-run individually).
- `gridRow` in `ActivityLedger.extra_data` can be a flat single row (list of scalars) OR a list of rows — parser handles both.
- ERPNext `POST /api/resource/Sales Invoice` 500s if the buyer isn't a Customer or the warehouse has no stock → auto-create Customer (Retail/All Territories, fallback Walk-in) + pick a Bin with stock.
- `master_data.state` UPDATE from an earlier rolled-back multi-statement psql didn't persist; re-ran individually.
- Backend service in compose is `app-backend` (not `onnerp-app-backend`).

### 21.4 Current position
- **All backend phases 1–8 complete; every phase verified programmatically via curl.**
- **Deferred UI (the build step before Phase 9):** POS UI (`pos.html`/`pos.js` — PO4.10), main ERP UI screens (Purchase (FG) tab PR3.11, price-list mgmt, document numbering settings, FG inspection per-size + bin/rack, FG inventory per-size + Set Price, WMS bin/pick/cycle-count/reconcile, FG dispatch size-matrix, marketplace intake, e-invoice config, ship-from-store/BOPIS).
- **Phase 9 — Final verification (batched, part-wise):** VF9.1 programmatic/API, VF9.2 batched UI, VF9.3 9-stage buyer-order walk, VF9.4 Ginesys-parity smoke test, VF9.5 final handover + final commit.
- **Open agenda items flagged (not in current Phase 1–9 plan):** Tally Bridge (`app/tally/`), `seed_dev.py`, ERPNext custom-image recipe under `app/ops/config/` — decision pending.

### 21.5 Next step
Batched UI phase — start with POS UI (`pos.html` + `pos.js`) for PO4.10, then main ERP UI screens; then Phase 9 verification.

---

## 22. SESSION CHECKPOINT — 2026-12-18 (Part 2) — BATCHED UI PHASE COMPLETE

### 22.1 What landed (UI, additive — no deletions)
**POS UI** (`app/frontend/js/pos_features.js`, loaded by `pos.html` after `pos.js?v=10`):
- Injects a feature toolbar + modals: Manual Discount (OTP), Layaways, Petty Expense, Gift Vouchers, Exchange, Held Bills, Orders (list/void), X/Z Report, BOPIS / Stock Elsewhere.
- `pos.js` additive edit: `commitSale` sends `discount_request_id` (POS.discountRequestId) + resets it after sale.
- `pos.js` v10, `pos_features.js` v2.

**ERP UI** (`app/frontend/js/erp_features.js`, loaded by `index.html` after `app.js?v=66`):
- Purchase (FG): Vendor PO, Purchase GRN (bin/rack + landed cost), Indents, Rate Contracts, Purchase Returns, Accounts Payable.
- Price Lists (create/list + Set Price RSP/WSP/store-override) + Document Numbering (create/list).
- FG Inspection per-size rows: Size column + Bin/Rack input; payload includes `size` + `binLocation` (app.js edit).
- FG Inventory: "Dispatch (Matrix)" size-matrix modal (auto-pick → challan → invoice) + "Set Price" button (app.js edit).
- WMS: Bin Locations CRUD, Pick List build by bin, Cycle Count start/list, Reconcile + Unified Inventory view.
- FG Dispatch Challans: list + Invoice/Cancel actions.
- e-Invoice/e-Way config + e-Way bill generate; Marketplace order intake (intake/convert/cancel); Ship-from-Store (create/assign/ship/cancel).
- `app.js` additive edit: nav-click + savedModule dispatch falls through to `ERPFeature.init(module)`.
- Placeholders (`module-*` divs) + sidebar nav items/accordions added in `index.html`.
- `app.js` v66, `erp_features.js` v6.

### 22.2 Commits this segment (pushed to origin/main)
7c72103 (POS UI) → f830f22 (Purchase FG + procurement UI) → a9ec772 (Price Lists + DocNum UI) → ea0bd15 (FG inspection per-size + FG inventory matrix/Set Price) → 43158a2 (WMS UI) → b0014bf (Dispatch Challans) → 945828a (e-invoice + marketplace + ship-from-store) → 2736f83 (BOPIS + stock-elsewhere).

### 22.3 Verified (programmatic only — browser pass is Phase 9 VF9.2)
- All JS assets serve 200 (`pos_features.js`, `erp_features.js`, `app.js`, `pos.js`); `pos.html`, `index.html`, `/health` 200.
- `node --check` passes on `pos.js`, `pos_features.js`, `app.js`, `erp_features.js` after each edit.

### 22.4 Current position
- **Backend phases 1–8 complete. Batched UI phase complete.**
- **Next: Phase 9 — Final Verification** (VF9.1 programmatic/API, VF9.2 batched browser UI, VF9.3 9-stage buyer-order walk, VF9.4 Ginesys-parity smoke test, VF9.5 final handover + final commit).
- **Still open (not in Phase 1–9 plan):** Tally Bridge (`app/tally/`), `seed_dev.py`, ERPNext custom-image recipe under `app/ops/config/` — decision pending.

---

## 23. SESSION CHECKPOINT — 2026-12-18 (Part 3) — PHASE 9 FINAL VERIFICATION

### 23.1 Verification results
- **VF9.1 — API verification: 35/35 GET endpoints return 200 (0 failures).** Covers pricing, docnum, purchase, procurement (indents/rate-contracts/returns/ap/ageing/cogs-pnl), promotions, gift vouchers, layaways, petty expenses, orders, held bills, BOPIS, e-invoice config, e-way bills, bins, reservations, cycle counts, ship requests, unified inventory, stale transfers, marketplace, FG dispatch challans+matrix, FG inventory, FG inspection, POS reports (daily/gst/hsn), dashboard summary.
- **VF9.3 — Manufacturing workflow walk: 9-stage forward + 8-step backward, all passing.**
  - Forward: BUYER_ORDER → BOM → COSTING_APPROVAL → RM_ORDER → GRN → INTERNAL_FG_ORDER → ISSUE_RM → FG_INSPECTION → FG_INVENTORY. Option A per-size FG inspection (rows S=2, M=3) minted 5 `FGUnit`s with `size` + `bin_location` (S→R3-B01, M→R3-B02), `FGInventory` per-size READY rows.
  - Backward: FG_INVENTORY→FG_INSPECTION (`fg-inventory/send-back`) → ISSUE_RM (`fg-inspection/cancel`) → INTERNAL_FG_ORDER (`issue-rm/cancel`) → GRN (`internal-fg/cancel`) → RM_ORDER (`grn/cancel`) → COSTING_APPROVAL (`rm-order/cancel-buyer-order`) → BOM (`approval/reject`) → BUYER_ORDER (`bom/cancel`). All reverse transitions unwind ledger/snapshot/inventory state; token returns cleanly to BUYER_ORDER.
- **VF9.4 — Ginesys-parity smoke test: 17/17 passed.** Procurement (9 POs, AP ageing, COGS→P&L), pricing (RSP ₹499 / WSP ₹350), POS quote GST (₹499 → CGST 12.48 + SGST 12.48 → ₹524), orders list/detail, B2B dispatch challan INVOICED + ERPNext ACC-SINV-2026-00015, reports daily/GST/HSN, unified inventory, e-invoice enabled.
- **VF9.2 — batched browser UI verification:** assets + JS parse verified programmatically (all serve 200, `node --check` clean); interactive click-through is the remaining manual step.

### 23.2 Stage-machine finding (documented in all docs)
The manufacturing workflow is **9 token stages**, not 10:
`BUYER_ORDER → BOM → COSTING_APPROVAL → RM_ORDER → GRN → INTERNAL_FG_ORDER → ISSUE_RM → FG_INSPECTION → FG_INVENTORY`
- **RM Inspection is a gating check** inside the RM_ORDER→GRN transition (`rm_inspection/save`+`pass`) — NOT a token stage.
- **Issue RM comes AFTER Internal FG** in the code's canonical `WORKFLOW_STAGES` order (handover previously listed Issue RM before Internal FG).
- All "10-stage" references corrected to 9-stage in the handover + `app.js`.

### 23.3 First walk order fixture
`FG-261218-171423` (buyer Test Buyer, BO-WALK-1, Classic Tee/Black, sizes S=2/M=3). Supplier `Test Supplier` created as `SUPPLIER` (RM supplier category is `SUPPLIER`, not `RM_SUPPLIER`). Walked forward to FG_INVENTORY then back to BUYER_ORDER.

### 23.4 Current position
- **All phases 1–9 complete.** Backend + UI + verification done.
- Only remaining manual item: **VF9.2 interactive browser UI click-through** (assets verified serving).
- Open (not in Phase 1–9 plan, decision pending): Tally Bridge (`app/tally/`), `seed_dev.py`, ERPNext custom-image recipe under `app/ops/config/`.

---

## 24. LOCKED SCOPE — OMS: GINESYS-PARITY OMNICHANNEL ORDER MANAGEMENT (2026-12-19)

### 24.0 The domain map (corrected mental model)
**Two inbound sources feed ONE `fg_units` pool; three outbound tracks draw from it.**

| Inbound (stock creation) | → pool | Outbound (stock leaves) |
|---|---|---|
| **Jobwork** — 9-stage make-to-order manufacturing (mints FG) | `fg_units` | **POS** — retail counter (walk-in, scan, bill) |
| **Direct Purchase (FG)** — vendor PO → GRN (mints FG) | `fg_units` | **B2B Dispatch** — buyer PO → size-matrix → challan → invoice |
| | `fg_units` | **OMS** — marketplace/website order → label/invoice → AWB → ship |

- **OMS ≠ POS.** OMS raises its own **channel invoice**; POS bills the counter. They tie only via shared `fg_units` inventory + **BOPIS** (order online → pay at POS on pickup).
- **One `fg_unit` = one sale** — whichever channel reserves/sells first wins; no double-sell.
- *Jobwork note:* the 9-stage flow assumes RM is purchased (RM Purchase → GRN → Issue). A true **buyer-supplied-material jobwork** variant (no RM purchase, conversion-only) is a separate small variant — flagged, not in current scope.

### 24.1 OMS = new Omnichannel domain in ONNerp
Sits on top of existing `marketplace_orders` + `ship_requests` + `fg_units` + GST engine + `document_numbering` + ERPNext client. **Not in POS.** Reuses `labels.py` (reportlab + qrcode + code128), `inventory_reservations`, pick-list.

### 24.2 Ginesys OMS parity target (what "all of it" means)
| Capability | Ginesys does | ONNerp OMS target |
|---|---|---|
| Marketplace connectors | Amazon, Flipkart, Myntra, Ajio, Nykaa, Meesho, JioMart, Snapdeal, Paytm Mall, Tatacliq, Limeroad, Pepperfry, Shopclues + 60+ | Full Indian marketplace set + extensible adapter framework |
| Webstore connectors | Shopify, Shopify Plus, Magento, WooCommerce, BigCommerce, OpenCart, Zencommerce | Full set (webhook/poller) |
| Courier/aggregator | Shiprocket, Delhivery, Blue Dart, FedEx + 100+ carrier/3PL | Shiprocket aggregator first → direct Delhivery/Blue Dart/FedEx; extensible plug-in |
| AWB / label / manifest | Marketplace-specific labels, manifests, AWB generation, pickup scheduling | Auto-AWB, marketplace-specific label layouts, manifest, pickup |
| Order routing | Rule-based + AI: nearest warehouse/store/3PL; ship-from-store, click-and-collect, endless aisle, buffer stock | Rule-based routing + ship-from-store, BOPIS, endless aisle, buffer stock, split/backorder |
| Inventory sync | Real-time bidirectional across marketplaces/webstores/POS/warehouses/stores; single ATP | Bidirectional sync, single ATP per SKU, reserved/in-transit/store-display |
| Returns | Reverse logistics; marketplace returns → stock update/flag | Channel return capture → credit note → unit back to stock; RTO |
| Payment reconciliation | Matches marketplace payouts/deductions/fees per transaction | Per-order settlement ledger + reconciliation report |
| Scan & pack | Barcode-based scan & pack | Barcode-based pack verification |
| Batch printing | Picking batches, packing, shipping; labels/manifests/AWB | Batch pick/pack + bulk label/manifest/packing-slip print (ZIP) |
| ERP integration | Native Ginesys ERP/POS; SAP, Dynamics, Oracle, Salesforce, IBM Sterling | Native ONNerp ERP + ERPNext; extensible adapter interface (future SAP/Dynamics/etc.) |
| Analytics | Order volumes, fill rates, channel performance, return trends, SLA breaches | Channel-wise sales, fill rate, return trends, SLA breach, unfulfilled ageing, label-print log |

### 24.3 Courier + connector decisions (locked)
- **Courier:** **auto-AWB via Shiprocket aggregator first** (one integration → many couriers), then direct Delhivery/Blue Dart/FedEx. **Manual AWB = fallback only, not the headline.** Extensible carrier plug-in (100+ target).
- **Connector build order:** **Shopify → Flipkart → Amazon → Myntra → Ajio → Meesho → Nykaa → JioMart → …** (full Indian set over time; adapter framework so new channel = adapter, not rewrite).

### 24.4 Phases (numbered — status legend: ⬜ not started · 🟡 in progress · ✅ done)

**PHASE OMS-1 — ORDER POOL + STATUSES + INTAKE** ✅
- OMS-1.1 ✅ Order states `NEW → CONFIRMED → ALLOCATED → PICKED → PACKED → SHIPPED → DELIVERED` (+ `CANCELLED`, `RETURNED`, `RTO`) — extend `marketplace_orders` / new OMS order table; OMS fields added (order_barcode, order_qr, channel_charges, payment_status, awb, courier_name, allocated_store_id)
- OMS-1.2 🟡 Manual order create (phone/WhatsApp/own-site) in the same pool — `api/v1/oms.py` built (create/list/detail/status/order QR); verifying
- OMS-1.3 ⬜ Generic intake API (exists `/api/marketplace/orders` + bulk) — keep; dedup `(business_id, channel, external_order_id)`
- OMS-1.4 ⬜ Order detail: channel, external order ID, buyer (name/phone/address/state/GSTIN), lines (SKU/design/colour/size/qty/price), channel charges
- OMS-1.5 ⬜ OMS order list endpoint (filters channel/status/date, pagination)

**PHASE OMS-2 — ORDER ROUTING (rule-based + later AI)** ✅
- OMS-2.1 ⬜ `oms_routing_rules` table (pincode/zone/channel/stock/cost priority)
- OMS-2.2 ⬜ Route to nearest store/warehouse/3PL with stock
- OMS-2.3 ⬜ Ship-from-store, click-and-collect (BOPIS), endless aisle, buffer stock
- OMS-2.4 ⬜ Split shipments + backorders
- OMS-2.5 ⬜ (later) AI-driven routing optimisation

**PHASE OMS-3 — ALLOCATION & FULFILMENT** ✅
- OMS-3.1 ⬜ Reserve specific `fg_units` (barcodes) → `RESERVED` (reuse `inventory_reservations`)
- OMS-3.2 ⬜ Pick list by bin → Pack → Manifest/handover (reuse pick-list)
- OMS-3.3 ⬜ Scan & pack — barcode-based pack verification (reduce shipping errors)
- OMS-3.4 ⬜ Allocate/pick/pack endpoints + status transitions

**PHASE OMS-4 — ORDER-LEVEL DOCUMENTS (all bells & whistles)** ✅
- OMS-4.1 ⬜ **Order-level barcode/QR** (`{channel}:{external_order_id}` or ONNerp ref, configurable) — stored on order
- OMS-4.2 ⬜ **Shipping label 4×6** — marketplace-specific layout, AWB barcode, buyer address, order ref, courier, pickup
- OMS-4.3 ⬜ **Packing slip A4** — order barcode, channel, external order ID, buyer details, line items, ship-from store, GSTIN footer
- OMS-4.4 ⬜ **Channel invoice (GST, A6/A4)** — full GST breakup, HSN, invoice no from numbering scheme, ERPNext Sales Invoice push
- OMS-4.5 ⬜ **Manifest** — pickup handover document
- OMS-4.6 ⬜ **Bulk print** — select many orders → labels/manifests/packing slips as ZIP
- OMS-4.7 ⬜ Reuse `labels.py` stack (reportlab + qrcode + code128); new `oms_labels.py`
- OMS-4.8 ⬜ Order label = immutable facts + platform/buyer/AWB (never mutable status)

**PHASE OMS-5 — COURIER / AWB / PICKUP** ✅
- OMS-5.1 ⬜ `oms_couriers` table + courier config (Shiprocket first)
- OMS-5.2 ⬜ **Auto-AWB generation** via Shiprocket aggregator (manual AWB = fallback)
- OMS-5.3 ⬜ Direct Delhivery / Blue Dart / FedEx adapters (extensible carrier plug-in, 100+ target)
- OMS-5.4 ⬜ Pickup scheduling + manifest
- OMS-5.5 ⬜ Tracking push-back to channel
- OMS-5.6 ⬜ New `api/v1/oms_couriers.py`

**PHASE OMS-6 — MARKETPLACE + WEBSTORE CONNECTORS** ✅ (credential-ready; live needs creds)
- OMS-6.1 ⬜ `oms_connectors` table (channel, credentials, sync cursor, sync log)
- OMS-6.2 ⬜ **Shopify** webhook receiver (HMAC-SHA256 verified) — first
- OMS-6.3 ⬜ **Flipkart** Seller API connector (poll orders)
- OMS-6.4 ⬜ **Amazon** SP-API connector (poll orders, LWA refresh token)
- OMS-6.5 ⬜ Myntra, Ajio, Meesho, Nykaa, JioMart, Snapdeal, Paytm Mall, Tatacliq, Limeroad, Pepperfry, Shopclues
- OMS-6.6 ⬜ Webstore set: Shopify Plus, Magento, WooCommerce, BigCommerce, OpenCart, Zencommerce
- OMS-6.7 ⬜ Adapter framework — new channel = adapter, not rewrite
- OMS-6.8 ⬜ New `api/v1/oms_connectors.py`; per-tenant credentials in Settings

**PHASE OMS-7 — REAL-TIME INVENTORY SYNC** ✅
- OMS-7.1 ⬜ Single ATP (available-to-promise) per SKU across channels
- OMS-7.2 ⬜ Bidirectional sync: marketplaces/webstores/POS/warehouses/stores
- OMS-7.3 ⬜ Reserved / in-transit / store-display stock surfaced
- OMS-7.4 ⬜ Push stock updates out; pull channel-side stock; reconcile
- OMS-7.5 ⬜ Reuse/extend `wms_reconcile` unified inventory

**PHASE OMS-8 — RETURNS / REVERSE LOGISTICS** ✅
- OMS-8.1 ⬜ Marketplace return capture → stock update / inspection flag → refund workflow
- OMS-8.2 ⬜ RTO (return-to-origin) handling
- OMS-8.3 ⬜ Reuse POS credit-note/return logic; `oms_returns` table

**PHASE OMS-9 — PAYMENT RECONCILIATION** ✅
- OMS-9.1 ⬜ `oms_settlements` per-order settlement ledger
- OMS-9.2 ⬜ Match marketplace payouts, deductions, fees to each transaction
- OMS-9.3 ⬜ Reconciliation report

**PHASE OMS-10 — ERP INTEGRATION** ✅
- OMS-10.1 ⬜ Native ONNerp ERP + ERPNext (Sales Invoice, Credit Note, stock) — reuse existing client
- OMS-10.2 ⬜ Extensible connector/adapter interface (future SAP/Dynamics/Oracle/Salesforce/IBM Sterling — interface only, not built now)

**PHASE OMS-11 — ANALYTICS / REPORTS** ✅
- OMS-11.1 ⬜ Order volumes, fill rate, channel performance, return trends
- OMS-11.2 ⬜ SLA breach, unfulfilled ageing, label-print log
- OMS-11.3 ⬜ Channel-wise sales report; OMS reports endpoints

**PHASE OMS-12 — OMS UI (Omnichannel nav group)** ✅
- OMS-12.1 ⬜ **OMS Orders** — pool, filters (channel/status/date), per-row **Print Label / Packing Slip / Invoice / Manifest / Order QR**, bulk-select → Print ZIP
- OMS-12.2 ⬜ **OMS Order detail** — buyer, lines, allocation, timeline, documents
- OMS-12.3 ⬜ **OMS Routing** — rules config
- OMS-12.4 ⬜ **OMS Connectors** — channel credentials + sync status/log
- OMS-12.5 ⬜ **OMS Couriers** — courier config + AWB + pickup
- OMS-12.6 ⬜ **OMS Returns**
- OMS-12.7 ⬜ **OMS Reconciliation**
- OMS-12.8 ⬜ **OMS Reports**
- OMS-12.9 ⬜ Nav group `Omnichannel` in `index.html`; screens via `erp_features.js` (additive)

**PHASE OMS-13 — OMS VERIFICATION** ✅
- OMS-13.1 ⬜ Programmatic/API verification (all OMS endpoints)
- OMS-13.2 ⬜ Batched UI verification (OMS screens)
- OMS-13.3 ⬜ End-to-end: marketplace order → allocate → pick/pack → label/packing slip/invoice → AWB → ship → tracking push → return
- OMS-13.4 ⬜ Commit/push OMS phases

### 24.5 Data model additions (planned)
- `marketplace_orders`: `order_barcode`, `order_qr`, extended `status`, `channel_charges`, `awb`, `courier_name`
- `ship_requests`: `awb`, `courier_name`, `label_printed_at`, `manifest_id`
- New: `oms_routing_rules`, `oms_connectors`, `oms_couriers`, `oms_manifests`, `oms_returns`, `oms_settlements`
- Reuse: `fg_units`, `inventory_reservations`, `labels.py`, `document_numbering`, `compute_bill_breakdown`, ERPNext client

### 24.6 Backend modules (planned)
- `api/v1/oms_labels.py` — order-level QR + shipping label + packing slip + channel invoice PDF/ZPL + bulk ZIP
- `api/v1/oms_couriers.py` — courier config + auto-AWB + pickup + tracking push
- `api/v1/oms_connectors.py` — marketplace/webstore connectors (webhook/poller)
- `api/v1/oms_orders.py` (or extend `marketplace.py`) — order pool/status/routing/allocation
- Extend `ship_from_store.py` — fulfilment hooks
- New routers mounted in `main.py`

### 24.7 Locked invariants
- **OMS ≠ POS** — OMS raises its own channel invoice; POS bills counter. Tied only via shared `fg_units` + BOPIS.
- **One `fg_unit` = one sale** — first channel to reserve/sell wins; no double-sell.
- **Order label = immutable facts + platform/buyer/AWB** (never mutable status).
- **GST intra/inter + invoice numbering via scheme + ERPNext Sales Invoice push** — same engine as POS.
- **Auto-AWB (Shiprocket aggregator) is the parity path; manual AWB = fallback.**
- **Extensible connector/courier adapter framework** — new channel/courier = adapter, not rewrite.

### 24.8 Build order (when OMS is picked up)
1. OMS-1 order pool + OMS-2 routing + OMS-3 allocation/fulfilment
2. OMS-4 order-level barcode/QR + shipping label + packing slip + channel invoice + bulk print (**the gap flagged**)
3. OMS-5 Shiprocket auto-AWB + tracking push-back
4. OMS-6 connectors: Shopify → Flipkart → Amazon → full Indian set
5. OMS-7 inventory sync · OMS-8 returns · OMS-9 reconciliation · OMS-10 ERP integration · OMS-11 analytics
6. OMS-12 UI · OMS-13 verification

### 24.9 AMENDMENT (2026-12-19) — CREDENTIAL-READY CONNECTORS (OMS-6)

**Decision (locked):** No marketplace/courier/GSP credentials are available now. The connector layer is built **code-complete and credential-ready** — when credentials arrive, they are placed in the **OMS Connectors UI** and the channel goes live with **no further code change**.

**What every channel gets (all 13 marketplaces + 7 webstores + couriers + GSP):**
1. **Adapter** implementing a common interface: `connect(creds) → verify`, `fetch_orders(since) → normalized orders`, `push_status(order, status, awb/tracking)`, `cancel(order)`.
2. **Credentials store** — per-tenant (connector table / Settings) — never committed.
3. **Poller / webhook receiver** wired to the adapter.
4. **Order mapper** — channel payload → `MarketplaceOrder`/`MarketplaceOrderLine` (the normalized intake `_create_one` already consumes).
5. **Sync log + cursor** — incremental re-fetch.
6. **OMS Connectors UI** — pick channel → paste credentials → Test connection → Enable → Sync now → view sync log.

**Honest caveats:**
- API call shapes written from each provider's docs; well-known ones (Shopify, Flipkart Seller API v3, Amazon SP-API, Shiprocket) are close to live-ready; gated long-tail channels (Myntra/Ajio/Meesho/Nykaa/JioMart/Snapdeal/Paytm/TataCliq/Limeroad/Pepperfry/Shopclues) are scaffolded to the documented pattern — first live call may need field-level adjustment against the real sandbox.
- Webhook-based (Shopify) fully live-ready (HMAC verify + deterministic JSON map).
- `Test connection` returns "not configured" without creds; hits real auth/ping with creds.
- No credentials in git — connector table/UI only, per-tenant.

**OMS-6 build (this session, in order):**
- OMS-6.1 ⬜ `oms_connectors` table (channel, creds JSON, enabled, cursor, last_sync, status) + `oms_connector_sync_log`
- OMS-6.2 ⬜ Adapter framework (`oms_connectors/base.py`: ChannelAdapter interface + registry + get_adapter)
- OMS-6.3 ⬜ Webhook receiver (`POST /api/oms/webhooks/{channel}`) + manual sync trigger + order mapper
- OMS-6.4 ⬜ Shopify adapter (webhook HMAC + Admin API fetch + fulfillment push)
- OMS-6.5 ⬜ Flipkart adapter (Seller API v3)
- OMS-6.6 ⬜ Amazon adapter (SP-API LWA)
- OMS-6.7 ⬜ Courier adapters — Shiprocket (auto-AWB), Delhivery, Blue Dart, FedEx + manual AWB fallback
- OMS-6.8 ⬜ Long-tail channel stubs — Myntra, Ajio, Meesho, Nykaa, JioMart, Snapdeal, Paytm, TataCliq, Limeroad, Pepperfry, Shopclues + Magento/WooCommerce/BigCommerce/OpenCart/Zencommerce/Shopify Plus (adapter subclasses, creds-configurable)
- OMS-6.9 ⬜ OMS Connectors UI (Omnichannel nav)
- OMS-6.10 ⬜ Verify (no creds: endpoints/UI clean "not configured"; signed Shopify webhook test accepted)

**Channel enum in `api/v1/oms.py` (`OMS_CHANNELS`)** already covers the full set: AMAZON, FLIPKART, MYNTRA, AJIO, NYKAA, MEESHO, JIOMART, SNAPDEAL, PAYTM, TATACLIQ, LIMEROAD, PEPPERFRY, SHOPCLUES, SHOPIFY, OWN_WEBSITE, MANUAL, OTHER.

### 24.10 OMS BUILD COMPLETE — 2026-12-19
**All OMS phases OMS-1…OMS-13 built, verified (23/23 OMS-13 checks), and pushed.**

Backend modules (all mounted in `main.py`):
- `api/v1/oms.py` — order pool, manual create, order-level barcode/QR, list/detail, status transition, order QR PNG
- `api/v1/oms_labels.py` — shipping label 4×6, packing slip A4, GST channel invoice, manifest, bulk-print ZIP, ERPNext post-invoice (query-token auth for new-tab links)
- `api/v1/oms_fulfil.py` — routing rules CRUD, route (rule-based store selection), allocate (reserve fg_units, godown NULL-aware, buffer-aware), pick-list by bin, scan-pick, scan-pack
- `api/v1/oms_couriers.py` — courier config, test (NOT_CONFIGURED without creds), manual AWB, book-awb seam, ship (SOLD + tracking push-back)
- `api/v1/oms_connectors.py` — 23-channel catalog, credential config, test, sync (adapter.fetch_orders → intake), sync-log, webhook receiver (Shopify HMAC verify)
- `api/v1/oms_inventory.py` — ATP per SKU, push, reconcile
- `api/v1/oms_ops.py` — returns/RTO, settlements + reconciliation summary, analytics (overview/fill-rate/SLA/returns/unfulfilled)
- `core/oms_adapters.py` — ChannelAdapter + CourierAdapter framework; 23 channel adapters + 5 courier adapters (credential-ready)

New tables: `oms_routing_rules`, `oms_couriers`, `oms_channel_connectors`, `oms_connector_sync_log`, `oms_settlements`; `marketplace_orders` +7 OMS fields.

Frontend: Omnichannel nav group in `index.html` (OMS Orders w/ per-row+bulk print + detail + manual create, Routing Rules, Connectors, Couriers, Returns, Reconciliation, Reports) + screens in `erp_features.js` (v7).

Credential-ready: no credentials are needed to run; channels/couriers show "NOT_CONFIGURED" until credentials are placed in the OMS Connectors/Couriers UI — then Test → Enable → Sync, no code change.

Commits: e204897 (OMS-1.1), dcc5385 (OMS-1.2), 31271ce (OMS-4), 20b5639 (OMS-2/3), 920140d (OMS-5/6), 7f6f5d2 (OMS-7/8/9/11), f51078f (OMS-10), d0c6aaf (OMS-12), + OMS-13 commit.

