# ONNerp — Project Handover

## Architecture
- `ONNerp/app/backend/`  → FastAPI (port 8020 → 8000), serves API + static frontend
- `ONNerp/app/frontend/` → static HTML/JS/CSS (served by FastAPI, mount `/app/frontend`)
- `ONNerp/app/tally/`    → Tally compatibility layer (empty for now)
- `ONNerp/erpnext/`      → ERPNext v15 stack (Docker, port 8080 internal)
- `ONNerp/compose.yml`   → 3 stacks on `onnerp_net`: app / erpnext / ops

## Backend layout
```
app/
  main.py                 # wires 16 routers + static mounts
  core/config.py          # settings (DATABASE_URL, SECRET_KEY, SMTP, app_name, cors)
  core/mailer.py          # SMTP send
  db/database.py          # engine, SessionLocal, Base, get_db, init_db
  security/auth.py        # bcrypt + JWT (reads JWT_SECRET or SECRET_KEY)
  models/                 # 22 legacy classes split into 4 files
    core.py               # Business, Settings, User, PasswordResetOTP
    master.py             # MasterData, MasterInventory, MasterFG, SequenceCounter
    workflow.py           # BuyerOrder, ActivityLedger, RMOrder, InspectionRecord,
                          # InternalFGOrder, CostingApproval, ShortfallTracking,
                          # FGInspectionRecord, DispatchRecord
    state.py              # InventorySnapshot, FGInventory, WorkflowState,
                          # StageTransition, WorkflowToken
  crud.py, schemas.py     # ported from legacy
  api/v1/                 # 16 routers (buyer_order, bom, costing_approval,
                          # rm_order, rm_inspection, grn, issue_rm,
                          # internal_fg_order, fg_inspection, fg_inventory,
                          # reports, utils, users, businesses,
                          # master_data, master_inventory)
```

## Database
- Container: `onnerp-app-db` (postgres:16-alpine)
- DB: `onnerp` / user `onnerp`
- Tables: 22 legacy models (via `Base.metadata.create_all`)
- Seeded:
  - Business: `BIZ-ONN-001` / slug `onn` / name `ONN Apparel`
  - User: `admin@onnerp.com` / `admin123` / role `admin` / business `BIZ-ONN-001`

## Auth
- JWT (HS256) via `pyjwt`
- Password hashing: `bcrypt` (raw)
- Token TTL: 24h
- Login: `POST /api/auth/login` with `{email, password, business_slug}`
- Header: `Authorization: Bearer <token>`

## Frontend
- `index.html` + `js/app.js` + `css/style.css`
- Served by FastAPI at `/` and `/login`
- Calls `/api/*` endpoints — identical paths to legacy
- No Node container needed (removed from compose)

## Workflow (10 stages, legacy)
BUYER_ORDER → BOM → COSTING_APPROVAL → RM_ORDER → RM_INSPECTION → GRN →
ISSUE_RM → INTERNAL_FG → FG_INSPECTION → FG_INVENTORY

## Running
```bash
cd ~/ONNerp && docker compose up -d
# open http://127.0.0.1:8020/login
```

## Roadmap
1. ERPNext integration: wire GRN / Issue RM / FG Inventory writes to Frappe API
2. Tally compatibility layer (export vouchers)
3. Billing (India GST + export invoices)
4. POS

## Known issues
- Legacy `production.py` router & old `tenants`/`production_orders` models removed
- SMTP not configured (OTP email will fail silently until `.env` filled)
