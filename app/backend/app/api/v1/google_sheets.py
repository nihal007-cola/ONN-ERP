"""Google Sheets / bulk export endpoints.

SECURITY: both endpoints dump data across every tenant. They are locked to
platform admins (user.business_id IS NULL and role='admin'). A tenant admin
(even with role='admin') is rejected — cross-tenant export must be
impossible from inside a tenant.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models import Base, User
from ...security.auth import get_current_user

router = APIRouter(prefix="/api/google-sheets", tags=["Google Sheets"])


def _require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.business_id is not None:
        raise HTTPException(status_code=403, detail="Platform admin only")
    if (current_user.role or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Platform admin only")
    return current_user


@router.get("/tables-list")
def list_tables(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_platform_admin),
):
    """List all tables in the database with row counts. Platform admin only."""
    try:
        tables = {}
        for model in Base.__subclasses__():
            table_name = model.__tablename__
            try:
                count = db.query(model).count()
                tables[table_name] = count
            except Exception as e:
                tables[table_name] = str(e)
        return {"status": "success", "tables": tables}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@router.get("/export-json")
def export_json(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_platform_admin),
):
    """Export all data as JSON. Platform admin only."""
    try:
        all_data = {}
        for model in Base.__subclasses__():
            table_name = model.__tablename__
            data = db.query(model).all()
            columns = [c.name for c in model.__table__.columns]
            rows = []
            for row in data:
                row_dict = {}
                for col in columns:
                    value = getattr(row, col)
                    if hasattr(value, "isoformat"):
                        value = value.isoformat()
                    row_dict[col] = value
                rows.append(row_dict)
            all_data[table_name] = rows
        return {"status": "success", "data": all_data}
    except Exception as e:
        return {"status": "error", "message": str(e)}
