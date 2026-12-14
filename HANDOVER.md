# ONNerp — Project Handover

## Repo
- GitHub: `git@github.com:nihal007-cola/ONN-ERP.git`
- Local: `~/ONNerp/`
- Latest commit: `6f35b16 chore: add .gitkeep to empty ops/tally dirs`

## Top-level structure
```
~/ONNerp/
├── app/              # EVERYTHING you build (backend + frontend + ops + tally)
├── erpnext/          # Upstream ERPNext (src/ — gitignored)
├── compose.yml       # 3 stacks on onnerp_net: app / erpnext / ops
├── .env / .env.example
├── .gitignore
├── HANDOVER.md
└── sessionhandover.txt
```

## app/ layout
```
app/
├── backend/          # FastAPI + SQLAlchemy + Postgres
│   ├── requirements.txt
│   └── app/
│       ├── main.py                  # 16 routers wired + static mounts
│       ├── core/{config,mailer,email}.py
│       ├── db/{database,session}.py
│       ├── security/auth.py         # bcrypt + JWT
│       ├── models/
│       │   ├── core.py              # Business, Settings, User, PasswordResetOTP
│       │   ├── master.py            # MasterData, MasterInventory, MasterFG, SequenceCounter
│       │   ├── workflow.py          # BuyerOrder, ActivityLedger, RMOrder, InspectionRecord,
│       │   │                        # InternalFGOrder, CostingApproval, ShortfallTracking,
│       │   │                        # FGInspectionRecord, DispatchRecord
│       │   └── state.py             # InventorySnapshot, FGInventory, WorkflowState,
│       │                            # StageTransition, WorkflowToken
│       ├── crud.py, schemas.py
│       └── api/v1/                  # 16 routers (buyer_order, bom, costing_approval,
│                                    # rm_order, rm_inspection, grn, issue_rm,
│                                    # internal_fg_order, fg_inspection, fg_inventory,
│                                    # reports, utils, users, businesses,
│                                    # master_data, master_inventory)
├── frontend/         # static HTML/JS/CSS (served by FastAPI)
│   ├── index.html
│   ├── login.html
│   ├── js/app.js
│   ├── css/style.css
│   └── assets/images/
├── ops/              # operational tooling (not business logic)
│   ├── dashboard/    # Flask ops dashboard :9002 (empty for now)
│   ├── config/       # cloudflared tunnel config
│   ├── scripts/      # launcher/backup shell scripts
│   └── backups/      # DB dumps
└── tally/            # Tally compatibility layer (empty — Phase 3)
```

## Architecture — 4 layers
1. **Frontend** — static HTML/JS/CSS, served by FastAPI, talks to `/api/*`
2. **Additional logic** — FastAPI + Postgres `onnerp` DB, owns 10-stage workflow + auth + multi-tenancy
3. **Tally compatibility** — `app/tally/`, XML exporters (empty — Phase 3)
4. **ERPNext v15** — Docker stack, unmodified, holds financial/stock truth

Two-DB model:
- **Layer 2 Postgres `onnerp`** — workflow truth (buyer order, BOM, WIP, RM inspections, size grids, stage ledger)
- **Layer 4 ERPNext MariaDB** — money/stock truth (stock valuation, GST, ledger, invoices)

## Workflow stages
`BUYER_ORDER → BOM → COSTING_APPROVAL → RM_ORDER → RM_INSPECTION → GRN → ISSUE_RM → INTERNAL_FG → FG_INSPECTION → FG_INVENTORY`

## Services (compose.yml)
| Service | Container | Port | Role |
|---|---|---|---|
| app-db | onnerp-app-db | — | Postgres 16 (workflow DB) |
| app-redis | onnerp-app-redis | — | sessions, rate limiting |
| app-backend | onnerp-app-backend | 8020→8000 | FastAPI + frontend |
| erpnext-db | onnerp-erpnext-db | — | MariaDB 10.6 |
| erpnext-redis | onnerp-erpnext-redis | — | ERPNext cache |
| erpnext-backend | onnerp-erpnext-backend | — | Frappe app server |
| erpnext-frontend | onnerp-erpnext-frontend | 8080 internal | nginx |
| dashboard | onnerp-dashboard | 9002→9000 | ops |
| cloudflared | onnerp-cloudflared | — | tunnel |

Note: `app-frontend` (Node) is **disabled** in compose — FastAPI serves static frontend.

## Database (Layer 2 — Postgres)
- DB `onnerp`, user `onnerp`, volume `app_pg_data`
- 22 legacy tables via `Base.metadata.create_all` on startup
- Seeded:
  - Business: `BIZ-ONN-001` / slug `onn` / name `ONN Apparel`
  - User: `admin@onnerp.com` / `admin123` / role `admin` / business `BIZ-ONN-001`

## Auth
- JWT (HS256) via `pyjwt`
- Password hashing: `bcrypt` (raw)
- Token TTL: 24h
- `POST /api/auth/login` body: `{email, password, business_slug}`
- Header: `Authorization: Bearer <token>`
- `JWT_SECRET` falls back to `SECRET_KEY` if unset

## Running
```bash
cd ~/ONNerp && docker compose up -d
# open http://127.0.0.1:8020/login
# login: admin@onnerp.com / admin123 / slug: onn
```

## Verified (this session)
| Check | Result |
|---|---|
| FastAPI import | OK |
| `/health` | OK — `{"status":"ok","app":"ONNerp"}` |
| `/` serves HTML | OK |
| `/api/auth/login` | OK — JWT with `business_id: BIZ-ONN-001` |
| DB tables | 22 legacy tables present |
| Seed data | 1 business, 1 admin |
| Compose config | valid |
| Git sync | `6f35b16` pushed |

## What is NOT done (next session)
1. **UI end-to-end test** — login + create buyer order + walk 1 stage via browser (baseline before ERPNext).
2. **ERPNext site** — never ran `bench new-site`. `erpnext-frontend:8080` serves nothing.
3. **ERPNext API keys** — `.env` has `ERPNEXT_API_SECRET` but no key/user.
4. **`erpnext/client.py`** — exists but unused; no router calls ERPNext.
5. **SMTP** — unconfigured in `.env` → OTP emails fail silently.
6. **Tally layer** — `app/tally/` empty.
7. **Billing (GST/export) + POS** — not started.
8. **Seed script** — seeding was done by hand; should be `app/ops/scripts/seed_dev.py`.

## Next session — recommended order
1. Verify UI end-to-end (login → buyer order → stage 1-2).
2. `docker exec onnerp-erpnext-backend bench new-site onn.localhost ...`
3. Create ERPNext API user + key/secret.
4. Rewrite `erpnext/client.py` to use `.env`.
5. Hook `grn.py` → ERPNext Purchase Receipt.
6. Hook `issue_rm.py` → ERPNext Stock Entry (Material Issue).
7. Hook `fg_inventory.py` → ERPNext Stock Entry (Manufacture).
8. Write seed script to replace manual DB seeding.
9. Tally layer.
10. Billing + POS.

## First command next session
```bash
cd ~/ONNerp && docker compose ps --format "table {{.Name}}\t{{.Status}}" && git log --oneline -3
```

## Warnings
- `docker compose down -v` **wipes** Postgres volume `app_pg_data` (loses seeded data).
- `DROP SCHEMA public CASCADE` on `onnerp` DB also loses all data — must re-seed.
- Do **not** run `docker compose up` without `-d` — blocks the terminal.
- `erpnext/src/` is gitignored — clone separately if rebuilding ERPNext image.
- Frontend backups (`*.bak-*`, `*.pre-*`) are gitignored.

## Test commands (sanity)
```bash
curl -s http://127.0.0.1:8020/health
curl -s -X POST http://127.0.0.1:8020/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@onnerp.com","password":"admin123","business_slug":"onn"}'
docker exec onnerp-app-db psql -U onnerp -d onnerp -c "\dt"
```

---

## ONNerp Labelled Plan — added 2026-11-28

### Source-of-truth rule
Live > Disk > Dump. When they disagree, the dump loses. The dump is for reading file contents, not for asserting state.

### Layer Map (L0–L4)
- L0 Platform & Delivery — Chromebook host, Docker Compose, Cloudflare Tunnel, fallback page, ops dashboard
- L1 Frontend — static HTML/JS/CSS served by FastAPI, calls /api/v1/*
- L2 Granular Backend Compatibility — FastAPI + Postgres workflow truth (16 routers, 22 tables, 10-stage ledger, multi-tenant auth)
- L3 Tally Compatibility — app/tally/ XML exporters/importers (EMPTY today)
- L4 ERPNext v15 — unmodified Docker, money truth (containers up, no site created yet)

### Milestones (tag every issue M#-# [L#]; anything else goes to Parked)
- M0 Baseline & Truth (L0–L4 audit) — M0-1 git truth; M0-2 live-vs-disk diff; M0-3 DB identity onnerp/onnerp postgres:16; M0-4 re-dump schema+stats; M0-5 browser walkthrough login→BuyerOrder→BOM; M0-6 frontend→API path audit; M0-7 isolate awsol-register-dashboard on :9000; M0-8 layer health snapshot. DoD: contradictions closed, layer status green/red per layer, fresh schema, recorded walkthrough.
- M1 Delivery & Fallback (L0) — M1-1 audit tunnel target; M1-2 static fallback page on Cloudflare Pages ("OfficesONN server is not up — contact OfficesONN"); M1-3 worker health probe; M1-4 runbook. DoD: Docker down shows fallback, up shows app.
- M2 Chromebook Resilience (L0) — M2-1 restart:unless-stopped; M2-2 survive reboot; M2-3 tunnel auto-restart; M2-4 disk guard. DoD: reboot → URL live in 2 min.
- M3 ERPNext Bring-Up (L4→L2) — M3-1 bench new-site; M3-2 API user+keys into .env; M3-3 rewrite erpnext/client.py; M3-4 grn.py→Purchase Receipt; M3-5 issue_rm.py→Material Issue, fg_inventory.py→Manufacture; M3-6 document two-DB contract. DoD: one GRN in UI → Purchase Receipt in ERPNext.
- M4 10-Stage Workflow Complete (L2+L1) — M4-1 walk all 10 stages; M4-2 reverse transitions at every stage; M4-3 stage-lock guards everywhere; M4-4 audit-trail UI; M4-5 seed_dev.py; M4-6 SMTP config. DoD: fresh DB+seed+full walkthrough incl. reverse; OTP email received.
- M5 Tally Layer (L3) — M5-1 define XML targets; M5-2 exporters.py; M5-3 importers.py; M5-4 /api/v1/tally/export router; M5-5 reconciliation report. DoD: export a month, import masters, zero-diff sample.
- M6 Billing + POS (L2+L1→L4) — M6-1 GST invoice; M6-2 export invoice; M6-3 PDF generation; M6-4 POS page + /api/v1/pos/sale→ERPNext Sales Invoice+Delivery; M6-5 payment modes. DoD: one GST PDF; one POS sale→ERPNext invoice+stock decrement.
- M7 Attendance & HR (L2+L1) — M7-1 Employee/AttendanceRecord/Shift models; M7-2 /api/v1/attendance; M7-3 grid UI; M7-4 optional ERPNext sync. DoD: 5 employees marked a day; grid shows it.
- M8 Multi-Tenant Hardening & Ops Dashboard (L2+L0) — M8-1 enforce no user without business_id; M8-2 rebuild ops/dashboard; M8-3 nightly backups; M8-4 restore runbook. DoD: dashboard green/red per container; backup restores.
- M9 MVP Release (all layers) — M9-1..M9-6 = M1,M2,M3,M4,M6,M8 done. DoD: one real user completes one buyer order end-to-end on public URL.

### Session discipline
Open every session with: "We are at M__-__, layer L__, DoD is ___." Every issue tagged M#-# [L#]; anything else goes to Parked. This session = M0 only (baseline + is-it-working-as-intended scoping). Do not touch M1–M9 in this session.

### M0-8 Layer health snapshot (fill in when M0 complete)
- L0: UNKNOWN
- L1: UNKNOWN
- L2: UNKNOWN
- L3: EMPTY (expected)
- L4: UP but NO SITE (expected)

---

## M0-8 Layer Health Snapshot — 2026-11-28

### L0 Platform & Delivery
- Docker Compose: up. app-backend, app-db, app-redis, erpnext-{db,redis,backend,frontend} healthy. 1 stale foreign container (awsol-register-dashboard-1 :9000). No onnerp-dashboard running (doc claim stale).
- Cloudflare tunnel: process running (per fingerprint); target unverified — see M1-1.
- Reboot resilience: UNKNOWN — see M2.
- Fallback page when Docker down: MISSING — see M1-2/M1-3.

### L1 Frontend
- Pages: index.html, login.html — both serve 200.
- app.js calls 22 endpoints. Matches live backend for: auth(old), businesses, users, bom, buyer-order, approval, rm-order, grn, master, utils.
- MISSING frontend calls for 6 backend routers (internal-fg, rm-inspection, fg-inspection, fg-inventory, issue-rm, bom/save per-FG). UI is ~40% of the 10-stage cycle.

### L2 Granular Backend (workflow truth)
- Postgres 16.16, db onnerp, user onnerp. 22 tables.
- 18 routers wired: old auth_router(/api/auth), businesses, users, master_data, master_inventory, buyer_order, bom, costing_approval, rm_order, rm_inspection, grn, issue_rm, internal_fg_order, fg_inspection, fg_inventory, reports, utils, google_sheets.
- ORPHANED on disk (not wired, M4 delete list): api/v1/production.py, api/v1/tenants.py, api/v1/auth.py (newer /api/v1/auth).
- Live login: POST /api/auth/login -> JWT with business_id BIZ-ONN-001. user id=2. Confirmed.
- DB contents: 1 business (BIZ-ONN-001), 1 user (admin@onnerp.com). All workflow tables empty. `settings` table is EMPTY (risk: get_default_sizes_list behavior — see M4-1).
- /app is bind-mounted from ~/ONNerp/app/backend — disk edits reflect live; no stale-container risk.

### L3 Tally Compatibility
- EMPTY. app/tally/ mounted at /app/tally. Zero code. Greenfield — same effort rebuild or amend.

### L4 ERPNext v15
- Containers running 18h. Image frappe/erpnext:v15.
- NO SITE CREATED. :8080 is internal-only (no host binding) — even post-bench-new-site, requires compose port mapping.
- No API key/user in .env. erpnext/client.py exists, unused by any router.

### Resolved confusions (do not re-litigate)
1. Git root = ~/ONNerp, HEAD=90ab930, only HANDOVER.md modified. Dump's "not a git repo" checked wrong path.
2. 90ab930 vs 6f35b16 = parent/child, both real.
3. DB = onnerp/onnerp Postgres 16.16. Dump's sneha_erp/awsol/psql17 retired.
4. Code identity: bind-mounted, no stale-container risk.
5. Old /api/auth is live; newer /api/v1/auth is orphaned (M4 deletes).
6. production.py still on disk (dump's "removed" claim false) — orphaned, M4 deletes.
7. :9000 = stale awsol-register-dashboard, not onnerp. onnerp-dashboard not running.
8. /app/tally mount confirms L3 dir is app/tally/, not ops/tally/.

### Baseline verdict
Amend, do not rebuild. Data model is correct. Clutter = 3 dead files + 6 missing UI panels + 3 stale docs + 1 stale container. All priced into M1–M4. No architectural change needed.

---

## M0-9 Architecture Decision — 2026-11-28

### Decision
AMEND, DO NOT REBUILD.

### Rationale
- L2 data model is correct (Business → User(business_id) → WorkflowToken → ActivityLedger → InventorySnapshot). Event-sourced 10-stage ledger with freeze gates, versioning, snapshot deltas — already sophisticated and working.
- 18 routers wired, 22 tables, JWT verified, seed (1 business + 1 admin) verified. Rebuild would throw away ~60% of L2 for no gain.
- Clutter is small: 3 dead files (production.py, tenants.py, api/v1/auth.py), 6 missing frontend stage UIs, 3 stale docs, 1 stale foreign container. All priced into M0-8 snapshot and M1–M4.
- Clutter does not need its own milestone. It is absorbed into M0-8 (baseline) + M4 (kill Stack B + build missing UI).

### What "amend" means concretely
- KEEP: all 22 tables, all 18 wired routers, JWT, seed, both frontend pages, L4 image, L0 compose + tunnel.
- DELETE (in M4): api/v1/production.py, api/v1/tenants.py, api/v1/auth.py.
- ADD: 6 missing frontend stage UIs (M4), real L3 tally code (M5), L0 fallback page + reboot resilience (M1+M2), L4 site + API + client.py + 3 hooks (M3).
- POST-M0-9 rule: nothing outside M0 will start until this decision is committed.

### Two-DB model confirmed (context for M3–M6)
- L2 Postgres = workflow truth (buyer orders, BOM, WIP, RM inspections, GRN, sizes).
- L4 ERPNext MariaDB = money/stock truth (valuation, GST, ledger, invoices).
- They are complementary, not competing. ERPNext has no native concept of 10-stage WIP; L2 does. L2 does not do GST/ledger; L4 does.

### Open sub-decision deferred to M3 (not blocking MVP)
- For each transaction (GRN, Issue RM, FG Manufacture): does L2 post ONLY to L2 ledger, or to L2 + ERPNext PR/SE? Answer at M3 based on integration effort. Either is compatible with "amend".

---

## ONNerp Comprehensive Architectural Handover — 2026-11-28

### 1. Project Vision & Goal
**ONNerp** is a multi-tenant apparel manufacturing ERP. It covers the entire apparel lifecycle: raw material (RM) buying, production, finished goods (FG), billing, POS, attendance, and Tally compatibility.
**Deployment Target:** Hosted locally on a Chromebook (Linux container), served to the public internet via a Cloudflare Tunnel + Cloudflare Worker fallback, with data stored in Docker volumes.

### 2. Source of Truth Rule
**Live > Disk > Dump.** When live system state, disk files, and old documentation disagree, trust the live system first. The database is **Postgres 16.16**, db/user `onnerp`. The git repo is rooted at `~/ONNerp/` (not `app/`).

### 3. The 5-Layer Architecture (L0–L4)

#### **L0: Platform & Delivery (Infrastructure)**
- **Host:** Chromebook (Linux container).
- **Orchestration:** Docker Compose (`~/ONNerp/compose.yml`).
- **Resilience:** All containers use `restart: unless-stopped`. A crontab `@reboot` job ensures the stack starts if the Chromebook reboots.
- **Networking (Cloudflare):**
  - A `cloudflared` Docker container tunnels public traffic to the internal network.
  - DNS CNAME `onnerp.officesofnawnitnihal.com` routes to the tunnel.
  - A **Cloudflare Worker** (`onnerp-gateway.nawnitnihal.workers.dev`) sits in front. It catches 5xx errors (if the Chromebook is offline) and serves a custom fallback page ("ONNerp is not up right now") with a contact email. The Worker code is at `app/ops/worker/`.

#### **L1: Frontend (User Interface)**
- **Tech:** Static HTML/CSS/JS.
- **Location:** `~/ONNerp/app/frontend/`.
- **Serving:** FastAPI mounts these files at `/`, `/login`, `/css`, `/js`, `/assets`.
- **State:** ~40% complete. The UI currently supports Login, Buyer Orders, BOM, Costing Approval, and RM Orders. It **is missing** UI for RM Inspection, GRN, Issue RM, Internal FG, FG Inspection, and FG Inventory.

#### **L2: Granular Backend Compatibility (Workflow Truth)**
- **Tech:** Python 3.13, FastAPI, SQLAlchemy, Postgres 16.
- **Location:** `~/ONNerp/app/backend/`.
- **Database:** `onnerp` (User: `onnerp`). Contains 22 tables (the 10-stage event-sourced ledger).
- **Live Auth:** Uses the *older* `security/auth.py` router at `/api/auth/login`. (An orphaned, newer `/api/v1/auth` exists but is not wired).
- **Wired Routers (18):** `auth_router, businesses, users, master_data, master_inventory, buyer_order, bom, costing_approval, rm_order, rm_inspection, grn, issue_rm, internal_fg_order, fg_inspection, fg_inventory, reports, utils, google_sheets`.
- **Orphaned Files (M4 delete list):** `production.py`, `tenants.py`, `api/v1/auth.py`.
- **The Golden Rule:** Postgres is the **source of truth** for workflow, buyer orders, BOM, WIP, and sizes. It uses an event-sourced ledger (`ActivityLedger`) with freeze gates and snapshot deltas.

#### **L3: Tally Compatibility**
- **Tech:** Python XML exporters/importers.
- **Location:** `~/ONNerp/app/tally/`.
- **State:** Empty greenfield. To be built in M5.

#### **L4: ERPNext v15 (Money & Stock Truth)**
- **Tech:** Frappe/ERPNext v15, MariaDB 10.6.
- **Location:** Docker containers (`onnerp-erpnext-backend`, `onnerp-erpnext-db`).
- **State:** Site `onnerp.local` exists. API key/secret configured in `.env`. `app/backend/app/erpnext/client.py` is fully functional and can ping ERPNext.
- **ERPNext Master Data:** Bootstrapped via CLI. Company: `ONN Apparel`, Supplier: `Test Supplier`, Item: `TEST-ITEM`, UOM: `Nos`, Item Group: `Products`, Warehouse: `Stores - ONN`.
- **Two-DB Model Confirmed:** ERPNext is the *money/stock truth* (GST, ledgers, valuation). L2 Postgres is the *workflow truth*. They are bridged via the API client.

### 4. The 10-Stage Workflow (L2)
`BUYER_ORDER → BOM → COSTING_APPROVAL → RM_ORDER → RM_INSPECTION → GRN → ISSUE_RM → INTERNAL_FG → FG_INSPECTION → FG_INVENTORY`

### 5. The Labelled Plan (M0–M9)
- **M0 Baseline & Truth** — ✅ Done. Verified git, DB, routers, and resolved all documentation contradictions.
- **M1 Delivery & Fallback** — ✅ Done. Cloudflare tunnel live, Worker fallback page live.
- **M2 Chromebook Resilience** — ✅ Done. Docker restart policies, crontab @reboot, disk space verified.
- **M3 ERPNext Bring-Up** — ✅ Done. API keys generated, master data seeded, `grn.py` API hook injected.
- **M4 10-Stage Workflow Complete (Current)** — Delete 3 dead files. Build 6 missing frontend UIs. Create `seed_dev.py`. Configure SMTP.
- **M5 Tally Layer** — Build XML exporters/importers.
- **M6 Billing + POS** — GST invoices, export invoices, POS sales → ERPNext.
- **M7 Attendance & HR** — Employee models, check-in/out grid.
- **M8 Multi-Tenant Hardening & Ops** — Enforce `business_id` invariant, rebuild ops dashboard, nightly backups.
- **M9 MVP Release** — One real user completes one buyer order end-to-end via public URL.

### 6. Immediate Next Steps (Where we left off)
1. Open the browser to `https://onnerp.officesofnawnitnihal.com/login`.
2. Log in with `admin@onnerp.com` / `admin123` / slug `onn`.
3. Click through "Buyer Orders" and "BOM" to identify exactly what breaks in the UI.
4. Start M4: delete orphaned files, add missing UI panels, build `seed_dev.py`.

### 7. Critical Secrets & Endpoints
- **L2 Live URL:** `https://onnerp.officesofnawnitnihal.com`
- **L2 Fallback URL:** `https://onnerp-gateway.nawnitnihal.workers.dev`
- **L2 Admin:** `admin@onnerp.com` / `admin123` / `onn`
- **ERPNext API:** URL `http://erpnext-frontend:8080`, Site `onnerp.local`, Key `cc7eb65e45a9d7d`, Secret `94bfa4ea81c40b9`

---

## M4 Progress Update — 2026-11-28 (Platform Admin & Auth)
- **Auth & Tenants:** Added strict multi-tenant validation to `forgot_password` API. Created the `platform-admin` tenant (`BIZ-SYS-001`) and user `nawnitnihal@gmail.com` to manage other tenants without breaking the "no user without business_id" rule.
- **UI Admin Panel:** Injected `#adminPanelSection` into `index.html`. It is strictly visible only when `activeBusinessSlug === 'platform-admin'`.
- **Modals:** Added standard `.modal` CSS for "+ Add Business" and "+ Add User". Fixed the z-index for the Forgot Password modal.
- **Dynamic Dropdowns:** The "Add User" modal now fetches all active businesses via `/api/businesses/` and populates the dropdown dynamically.
- **Security:** Patched `businesses.py` and `users.py` to allow platform admins to manage tenants.
- **Next Step:** M4-3 — Build the 6 missing frontend UI panels (RM Inspection, GRN, Issue RM, Internal FG, FG Inspection, FG Inventory) to complete the 10-stage workflow in the browser.

---

## Developer Rules & UI Patterns (M4) — 2026-11-29

1. **No New JS:** Do not create new JavaScript functions or architectural layers unless specifically requested. Reuse what exists.
2. **Toast Notifications:** Use the existing global `showToast(msg, type)` function for all success/error notifications. Do not use `alert()`.
3. **Modal Design DNA:** All new modals must use `<div class="modal" id="...">` and `<div class="modal-box">` with a standard `<h2>` header and `<button class="modal-close">`. Do not use custom HTML structures.
4. **Tenant Invariant:** There must be NO user without a `business_id`. The Platform Admin is a tenant (`platform-admin` / `BIZ-SYS-001`).
5. **Injection Pattern:** Because the main `app.js` is scoped, any DOM-onclick handlers must have their corresponding JS defined directly inside `index.html` in a global `<script>` tag.
6. **Admin Security:** Frontend hides the Admin panel if `activeBusinessSlug !== 'platform-admin'`. Backend strictly rejects `/api/businesses/` and `/api/users/` requests unless the JWT belongs to `BIZ-SYS-001`.

---

## Session Working Protocol — 2026-11-29

These are the operating attributes for every LLM-assisted session on this project. They override any prior chat convention.

1. **ERP sanity marker:** Every assistant reply MUST begin with the literal token `ERP` as a sanity marker. Absence of `ERP` means the reply is suspect and must be ignored.
2. **One shell command at a time:** The assistant gives exactly ONE shell command per turn. The user runs it and pastes the result. Only then does the assistant issue the next single command. No multi-command blocks, no "run these three things."
3. **Do not assume — check before editing:** No file edit, no commit, no claim of state is made from documentation alone. Verify live/disk first (`git status`, `tail`, `cat`, `ls`, curl). This extends the existing "Live > Disk > Dump" rule to *edits*, not just *readings*.
4. **Progress is written into HANDOVER.md:** When a milestone step or sub-step is completed, the progress is recorded in this file. Chat alone is not a record.
5. **Considerable changes are logged in HANDOVER.md AND git:** Any non-trivial change gets a handover entry and a git commit. Trivial changes (typos, whitespace) may skip the commit but still get a handover note if they affect behavior.
6. **These protocol attributes live in HANDOVER.md:** This section itself is the record. Future sessions inherit the protocol from here, not from chat history.
7. **No New JS (inherited):** Reuse existing functions and CSS. See Developer Rules above.
8. **Date every amendment:** All handover amendments carry an ISO `YYYY-MM-DD` date in the heading or body. No undated amendments.

---

## Correction — M4-B Phantom Task — 2026-11-29

**The "6 missing UI panels" premise was false.** Verified live via grep + `sed` on `app/frontend/index.html` and `js/app.js`:

- All 10 stage nav-items exist (lines 245–321).
- The nav dispatcher (`app.js` line ~5884) has `else if` branches for all 10 modules, calling `refreshRMInspections()`, `refreshGRNOrders()`, `refreshIssueRMOrders()`, `refreshInternalFGOrders()`, `refreshFGInspections()`, `refreshFGInventory()`.
- All 10 `#module-<STAGE>` containers exist in `index.html` (lines 571–1021), each with a `.data-table`, a `<tbody id="...Body">`, a search box, and a Refresh button.

**Revised M4-B definition:** Not "build 6 panels." Instead: **browser end-to-end test of the 10-stage UI**, fix what actually breaks. Shell inspection cannot prove runtime behavior — only the browser can.

Prior session report (`ONNerp_sessionreport.txt`) is stale on this point. Do not re-open the "missing panels" task.

---

## Load Test Results — 2026-11-29

Locust: 15 users, ramp 3/s, 5 min, host `http://127.0.0.1:8020`, 2 tenants
(`onn` ×8, `sheriff-menswear` ×7). Locustfile committed at `80aa802`.

- **Read endpoints:** 1,477 reqs, 0 failures, aggregate **p95 = 43ms**. PASS.
- **Login endpoint:** 17 reqs, **7 × 429 (rate limiter)**, p95 = 570ms on successes (bcrypt cost).

**Verdict:** Option A goal (p95 < 500ms excluding login) **PASS**.

**Caveat for M8:** login rate limiter at current budget will lock out legitimate
users at morning login surge (15 users in <5s → 41% 429s). Consider widening
the budget or adding per-IP exponential backoff.

Original locustfile header ("0% failures, p95 < 500ms aggregated") is
unachievable with login in the mix; superseded by Option A.

---

## M4-B: Add Business Form Unification — 2026-11-29

**Issue:** Two "Add Business" flows existed. The admin nav-item opened `addBusinessModal` (Name only — no GST, no Address), which called one of two duplicate `saveBusiness()` copies that POST `{id, slug, name}` only. GST/Address/PAN silently dropped.

**Root cause:** `newBusinessModal` + `createBusiness()` (app.js:6471) already capture GST/Address/PAN/State/legal_name/logo and send the full payload. But nav pointed at the legacy minimal modal, and Block 1 + Block 2 held shadowed duplicate `autoGenBizData`/`saveBusiness` definitions.

**Fix (Option A — unify, no new JS):**
- Deleted `addBusinessModal` HTML (was lines 381–399).
- Deleted both `autoGenBizData()` copies and both `saveBusiness()` copies.
- Repointed `openAddBusinessModal()` body to `openModal('newBusinessModal')` — one line change.
- Nav line 347 unchanged: already inside `adminPanelSection`, so still platform-admin-only.
- Net diff: `-86 / +1` on `index.html`. No changes to `app.js`.

**Preserved (verified):** `openAddUserModal`, `fetchBusinessesForDropdown`, live `saveUser` (with `role`), `createBusiness`.

**Verification:** `HTML parses`; `grep` for `addBusinessModal|autoGenBizData|saveBusiness` = 0; `/` and `/login` both 200; page references `newBusinessModal` ×3.

**Backup:** `app/frontend/index.html.bak-m4b` (gitignored).

**Result:** Adding a business now always captures GST No. and Address — both were already in the full modal, just never reachable from the admin nav.

---

## M4-B: Add Business / Add User Deduplication — 2026-11-30

**Requirement locked:** "Add Business" and "Add User" exist exactly once each, visible only in platform-admin login. Backend gate (frontend hides admin nav unless `activeBusinessSlug === 'platform-admin'`) already enforced via `adminPanelSection`.

**Found on disk:** 5 competing business modals, 4 competing user modals, duplicate IDs `businessModal` ×2, `userModal` ×2. Layout break (table pushed below sidebar) traced to a −3 div imbalance.

**Root cause chain:**
1. Prior M4-B surgery (commit `b03c764`) deleted `addBusinessModal` lines 381–399 but left a 7-line orphan block (380–386) with delta −3 divs. `html.parser` leniency hid it; the browser's parser closed an outer container early → layout break.
2. Two more legacy modal pairs existed at 432–457, 459–487, 490–514, 515–543 (`businessModal` ×2, `userModal` ×2) — internally balanced but dead orphaned markup.

**Fix:**
- Deleted orphan block 380–386 (delta −3 → balances file).
- Deleted 432–543 (dead duplicate modals, internal delta 0).
- File now: `502/502` divs, delta 0.
- Survivors verified: `newBusinessModal`, `editBusinessModal`, `addUserModal`, `editUserModal` — exactly one of each.
- Nav repoint from prior commit stands: `openAddBusinessModal()` → `openModal('newBusinessModal')`.

**Known pre-existing (not touched):**
- Duplicate IDs `adminPanelSection` (345, 366) and `fgInspOrderId` — outside M4-B scope, flagged for M8 hardening.

**Verification:** page 200; browser hard-refresh confirmed sidebar layout restored, Add Business opens full modal (GST/Address/PAN/State), Add User modal opens with dynamic business dropdown, Edit Sheriff pre-fills GST `29ABCDE1234F1Z5` / PAN `ABCDE1234F` / state Karnataka / address.

**Backups (gitignored):** `index.html.bak-m4b`, `index.html.bak-orphans`.

---

## Grand Architecture Update & Scope Lock — 2026-11-30

### 1. Navigation Structure (Top-Level)
- **Dashboard**
- **Master Data** (Unified: Parties, RM, FG, Categories)
- **Manufacturing** (Collapsible menu: current 10-stage workflow)
- **Direct Sales** (POS: B2B / B2C adaptability)
- **Human Resources** (Attendance + Payroll)
- **Tally Bridge** (L3)
- **Reports** (Global)
- **Admin** (Platform Admin only)

### 2. Dual-Mode Business Logic
- **Manufacturing:** Buys raw materials. Builds inventory (the 10-stage flow).
- **Direct Sales (POS):** Buys finished goods. Sells directly to buyers.
- **Unified Master:** A single master list for all Parties (Suppliers/Buyers) and Items (RM/FG). No duplicate customer lists. 
- **UI Consistency Rule:** All purchase orders, invoices, and new module screens MUST use the existing `.form-card`, `.table`, and `.modal` CSS DNA. No new JS frameworks. It must look like one app.

### 3. Milestone Restructuring (QA deferred to end)
- **M4 (Build & Complete):** Finish 10-stage UI. Scaffold Direct Sales, Human Resources, Tally Bridge. No final QA yet.
- **M5 (Tally Bridge):** `app/tally/` exporters.
- **M6 (Billing & Direct Sales):** GST invoices. B2B/B2C POS → ERPNext.
- **M7 (Human Resources):** Attendance + **Payroll**.
- **M8 (Hardening & Ops):** Multi-tenant invariant enforcement. Fix `boot.log` dashboard error. Nightly backups.
- **M9 (Final QA & MVP):** Entire app QA. Full walkthroughs. Deployment to AWS/On-Prem is post-M9.

---

## Session Summary & Handover — 2026-11-30 (End of Chat)

### 1. Current Status (M4-B / M5 / M6 / M7 Scoping)
- **Architecture:** Shifted from a single 10-stage manufacturing app to a **Dual-Mode ERP**.
- **Navigation Refactored:** Main nav is now: Dashboard, Master Data, Manufacturing (collapsible), Direct Sales (POS), Human Resources, Tally Bridge, Admin.
- **Manufacturing Menu:** Converted to a native HTML `<details>` accordion. 10 stages now live inside it. No new JS needed.
- **Direct Sales (POS):** Scoped. Supports B2B (wholesale) and B2C (retail). Unified Master Data (Parties, RM, FG).
- **Human Resources (HR):** Scoped. Includes Attendance + **Payroll** (crucial update).
- **Tally Bridge:** Scoped. `app/tally/` will house XML exporters.
- **QA:** Deferred to M9. We are building the complete UI first.

### 2. Immediate Next Step (M4-B UI Polish)
- **Issue 1:** `RM_INVENTORY` and `MASTER_FG` are still trapped outside the Master Data group and sitting inside/above Manufacturing.
- **Issue 2:** `FG_INVENTORY` needs to move into the Manufacturing group (it is currently under Master Data).
- **Issue 3:** Nav alignment is off (indentation of sub-items needs CSS tweaking).
- **Next Task:** Fix the Master Data vs Manufacturing HTML boundaries, adjust the `<details>` CSS for perfect alignment, and ensure all 10 stages are inside Manufacturing.

### 3. Backend Status (L2 & L4)
- **L2 (FastAPI):** Stable. Validated with Locust (15 users, p95 43ms). `createBusiness()` validates all fields except Logo. `autoGenNewBusinessFields()` restored for ID/Slug.
- **L4 (ERPNext):** Site created, master data seeded, `client.py` ready. Awaiting POS/Billing integration.

### 4. Grand Plan (M4–M9)
- **M4:** Finish UI. Scaffold Direct Sales, HR, Tally. Fix nav alignment.
- **M5:** Tally XML Bridge.
- **M6:** Billing & POS (B2B/B2C) → ERPNext Invoices.
- **M7:** HR + Payroll.
- **M8:** Hardening (multi-tenant, backups, dashboard Dockerfile).
- **M9:** Final QA (Manufacturing walkthrough, POS checkout, OTP email). AWS/On-prem deployment post-M9.

### 5. Chat Attributes (Locked)
- **ERP Marker:** Every reply MUST start with `ERP`.
- **One Command:** Exactly one shell command per turn. Wait for output.
- **Check Before Edit:** No blind edits. Verify live files/DB first.
- **Log Everything:** Considerable changes go to `HANDOVER.md` AND git commit.
- **No New JS:** Reuse existing `.nav-item`, `.form-card`, `.table` patterns. 
- **Date Every Amendment:** ISO YYYY-MM-DD on all handover entries.

### 6. Critical Credentials (for next session)
- **ONN Admin:** `admin@onnerp.com` / `admin123` / `onn`
- **Platform Admin:** `nawnitnihal@gmail.com` / `nihalandnihal` / `platform-admin`
- **Sheriff Admin:** `nihalnawnit@gmail.com` / `nihalandnihal` / `sheriff-menswear`

### 7. Known Issues / Tech Debt
- Duplicate IDs: `adminPanelSection`, `fgInspOrderId` (deferred to M8).
- Missing Dockerfile in `app/ops/dashboard` (deferred to M8).
- `saveUser` still has a shadowed dead copy in `index.html` (harmless, M4-B cleanup).

**REMINDER TO AI:** All replies start with ERP. One command at a time. Check before editing.

---

## Addendum — 2026-12-13 (Session 2)

### Grand scheme — 5 layers
| Layer | What | Stack |
|---|---|---|
| **1. ERP frontend** | `index.html` + `app.js` | Static HTML/JS, served by FastAPI |
| **1b. POS frontend** | `pos.html` — PWA + Android | Static + Service Worker + Capacitor |
| **2. Additional logic** | FastAPI + Postgres `onnerp` | Workflow, auth, multi-tenant |
| **3. Tally compatibility** | `app/tally/` | XML exporters |
| **4. ERPNext v15** | Docker | Money/stock truth |

Layers 1 and 1b share the same `/api/*` backend. POS is a separate UI shell, not a separate backend.

### Multi-store model (LOCKED)
- One tenant → **unlimited stores**.
- Store types: `WAREHOUSE | GODOWN | RETAIL_STORE | POS`.
- Retail store = POS outlet. Store receives stock via **Stock Transfer Request** (not a supplier PO).
- Tenant buys FG from external **FG_SUPPLIER** via **Outward Purchase Order** — separate flow.
- Party types in `master_data.category`: `BUYER`, `RM_SUPPLIER`, `FG_SUPPLIER`, `RETAIL_STORE`.

### Barcode model (LOCKED)
- **One barcode per physical FG unit.** Used for POS sale, traceability, transfers, returns.
- Minted **once** at stock build at **tenant level** (FG Inspection PASS, or Outward PO GRN).
- **Never minted at store.**
- Recommended symbology: **QR** (mobile camera + hardware scanner both work).
- Recommended format: `ONN-{business_short}-{seq}`, per-business sequence.

### Anti-leak / segregation (LOCKED)
Three levels:
1. Tenant → Tenant: `business_id` on every table (already enforced).
2. Store → Store within tenant: `users.store_id` (nullable). NULL = tenant admin, non-null = store-scoped.
3. Godown → Godown: same as store-to-store.

### POS parity with Ginesys
Functional target: identical to Ginesys POS on features + output. Runs on ERPNext backbone.
- Offline-first PWA (IndexedDB + Service Worker + `offline_id` dedup). Reference: POSNext.
- Android app via Capacitor (wraps same `pos.html`).
- Indian payments: cash, card EDC, UPI intent, wallet, gift voucher, credit, split tender, EMI.
- GST invoice + e-invoice IRN (turnover-dependent).
- Printer compatibility: thermal 58/80mm ESC/POS, A4 laser, label printers (ZPL/TSPL), Android built-in.

Full POS design: see **`BARCODE_POS_PLAN.md`**.

### New milestone order
**X → Z → Y → Y2**
1. **X: Foundation** — `stores`, `fg_units`, minting hook, barcode gen, label print UI.
2. **Z: Multi-store** — `stock_transfers`, scan-in/scan-out.
3. **Y: POS v1** — `pos_orders`, PWA, offline queue, GST invoice, Android thermal print.
4. **Y2: POS v2** — promotions, gift vouchers, e-invoice IRN, WebUSB thermal.

### New tables planned (not yet created)
- `stores` — id, business_id, name, type (WAREHOUSE/GODOWN/RETAIL_STORE/POS)
- `fg_units` — barcode (unique), business_id, store_id (nullable), master_fg_id, source, status, minted_at
- `stock_transfers` — barcode, from_store_id, to_store_id, status, scanned_out_at/by, scanned_in_at/by
- `pos_orders` — store_id, cashier_id, total, paid, payment_method, status
- `pos_order_lines` — pos_order_id, barcode, sku_id, unit_price
- `users.store_id` — new nullable column

### Verified state (2026-12-13)
- FastAPI import OK; `/health` OK
- All `/api/*` routes 200 (9 stage endpoints verified)
- `GET /api/businesses` + `/api/users` → 403 for tenant admin (correct behavior — platform-only)
- 3 businesses, 3 users, 2 buyers, 2 suppliers, 3 buyer orders, 0 inventory
- Git synced: latest commit before this addendum

### Open questions blocking implementation
1. Barcode symbology — **QR recommended**
2. Barcode format — **short `ONN-{short}-{seq}` recommended**
3. Sequence scope — **per business recommended**
4. Direct-sell minting screen — **new "Direct Stock Intake" recommended**
5. Stores created via admin add-store form — **confirm**
6. Stock transfer approval — **tenant admin only recommended**
7. Android toolchain — **Capacitor recommended**
8. ESC/POS library — **native (Android SDK) for thermal; `python-escpos` for server-side**
9. UPI intent — **direct `upi://pay?...` deep-link recommended**
10. E-invoice IRN — v1 or v2 — **turnover-dependent**
11. Card EDC — **physical terminal log only in v1; Pinelabs/Razorpay API in v2**

### Next session — first command
```bash
cd ~/ONNerp && docker compose ps --format "table {{.Name}}\t{{.Status}}" && git log --oneline -3 && head -60 BARCODE_POS_PLAN.md && head -60 HANDOVER.md

---

## Addendum — 2026-12-14 (Grand Scheme & RBAC)

### The 5 Core Domains of ONNerp
1. **Manufacturing** (Buyer Order → 10-stage workflow → FG Inventory)
2. **Purchase** (Vendor PO → Vendor GRN → FG Inventory)
3. **Retail (POS)** (Stock Transfer → Store GRN → POS Billing → Returns)
4. **Human Resources** (V2)
5. **Tally Bridge** (Financial sync)

### 3-Tier Auth / RBAC Model
Implemented via `users.role` and `users.store_id`:
1. **Tenant Admin (`role='admin'`, `store_id=NULL`)** — Full access to all domains.
2. **Manufacturing (`role='manufacturing'`, `store_id=NULL`)** — Access to Manufacturing & Purchase. Blocked from Retail/POS.
3. **Retail (`role='cashier'`, `store_id='ST-...'`)** — Access to POS only, strictly scoped to their assigned store.

### Final POS Frontend Menu
- Stock Transfer Request
- Store GRN
- POS Billing (formerly Invoicing)
- Returns & Exchanges
- Shift & Cash Management
*(Vendor PO is moved to the Purchase domain, not POS).*
