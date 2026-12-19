from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .core.config import settings
from .db.database import Base, engine, init_db
from .security.auth import router as auth_router
from .api.v1 import (
    businesses, users, master_data, master_inventory, buyer_order, bom,
    costing_approval, rm_order, rm_inspection, grn, issue_rm,
    internal_fg_order, fg_inspection, fg_inventory, reports, utils, google_sheets, pos, purchase, labels, pos_extras, pos_reports, pricing, docnum, procurement, discount_approval, layaway, petty_expense, pos_orders, einvoice, wms, ship_from_store, marketplace, wms_reconcile, fg_dispatch, oms, oms_labels, oms_fulfil, oms_couriers, oms_connectors, oms_inventory, oms_ops,
)

app = FastAPI(title=settings.app_name, version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# routers that already declare /api in their own prefix
app.include_router(auth_router)
app.include_router(businesses.router)
app.include_router(users.router)

# every other router mounts under /api so the frontend's API.baseUrl='' + '/api/...' works
for r in (master_data.router, master_inventory.router, buyer_order.router,
          bom.router, costing_approval.router, rm_order.router,
          rm_inspection.router, grn.router, issue_rm.router,
          internal_fg_order.router, fg_inspection.router, fg_inventory.router,
          reports.router, utils.router, google_sheets.router, purchase.router):
    app.include_router(r, prefix="/api")
app.include_router(pos.router)  # already declares /api in its own prefix
app.include_router(labels.router)  # already declares /api in its own prefix
app.include_router(pos_extras.router)  # already declares /api in its own prefix
app.include_router(pos_reports.router)  # already declares /api in its own prefix
app.include_router(discount_approval.router)  # already declares /api in its own prefix
app.include_router(layaway.router)  # already declares /api in its own prefix
app.include_router(petty_expense.router)  # already declares /api in its own prefix
app.include_router(pos_orders.router)  # already declares /api in its own prefix
app.include_router(einvoice.router)  # already declares /api in its own prefix
app.include_router(wms.router)  # already declares /api in its own prefix
app.include_router(ship_from_store.router)  # already declares /api in its own prefix
app.include_router(marketplace.router)  # already declares /api in its own prefix
app.include_router(wms_reconcile.router)  # already declares /api in its own prefix
app.include_router(fg_dispatch.router)  # already declares /api in its own prefix
app.include_router(oms.router)  # already declares /api in its own prefix
app.include_router(oms_labels.router)  # already declares /api in its own prefix
app.include_router(oms_fulfil.router)  # already declares /api in its own prefix
app.include_router(oms_couriers.router)  # already declares /api in its own prefix
app.include_router(oms_connectors.router)  # already declares /api in its own prefix
app.include_router(oms_inventory.router)  # already declares /api in its own prefix
app.include_router(oms_ops.router)  # already declares /api in its own prefix
app.include_router(pricing.router)  # already declares /api in its own prefix
app.include_router(docnum.router)  # already declares /api in its own prefix
app.include_router(procurement.router)  # already declares /api in its own prefix

@app.on_event("startup")
def _startup():
    init_db()

@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}

@app.get("/health/db")
def health_db():
    try:
        with engine.connect() as c: c.execute(text("SELECT 1"))
        return {"status": "ok", "db": "postgres"}
    except Exception as e:
        raise HTTPException(503, f"DB error: {e}")

_FE = Path("/app/frontend")
if _FE.exists():
    for d in ("css", "js", "assets"):
        p = _FE / d
        if p.exists(): app.mount(f"/{d}", StaticFiles(directory=p), name=d)
    app.mount("/static", StaticFiles(directory=_FE), name="static")
    @app.get("/")
    def _idx(): return FileResponse(_FE / "index.html")
    @app.get("/login")
    @app.get("/login.html")
    def _lgn(): return FileResponse(_FE / "login.html")
    @app.get("/pos")
    @app.get("/pos.html")
    def _pos(): return FileResponse(_FE / "pos.html")
    @app.get("/favicon.ico")
    def _fav(): return FileResponse(_FE / "assets/images/favicon.ico")
