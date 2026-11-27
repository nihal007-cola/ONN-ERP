from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.auth import router as auth_router
from app.api.v1.production import router as production_router
from app.api.v1.tenants import router as tenants_router
from app.core.config import settings
from app.db.session import Base, engine
from app.erpnext.client import erpnext_client
import app.models.core  # noqa: F401
import app.models.production  # noqa: F401


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(tenants_router)
app.include_router(production_router)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}


@app.get("/health/db")
def health_db():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "db": "postgres"}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"DB error: {e}")


@app.get("/health/erpnext")
async def health_erpnext():
    try:
        res = await erpnext_client.ping()
        return {"status": "ok", "erpnext_user": res.get("message")}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"ERPNext error: {e}")
