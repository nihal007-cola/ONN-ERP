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
