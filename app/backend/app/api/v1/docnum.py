"""Document Numbering Scheme CRUD + preview (Phase 2)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...models.master import DocumentNumbering
from ...security.auth import current_business_id
from ...core.docnum import _fy_label

router = APIRouter(prefix="/api", tags=["Document Numbering"])


class DocNumIn(BaseModel):
    doc_type: str
    basis: str = "ORG"          # SITE | ORG | ORG_GROUP
    site_id: Optional[str] = None
    prefix: str = ""
    suffix: str = ""
    auto_length: int = 4
    next_seq: int = 1
    is_active: bool = True


@router.get("/document-numbering")
def list_docnum(db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    rows = db.query(DocumentNumbering).filter(DocumentNumbering.business_id == business_id).order_by(DocumentNumbering.doc_type.asc()).all()
    return [{
        "id": r.id, "doc_type": r.doc_type, "basis": r.basis, "site_id": r.site_id,
        "prefix": r.prefix, "suffix": r.suffix, "auto_length": r.auto_length,
        "next_seq": r.next_seq, "is_active": r.is_active,
    } for r in rows]


@router.post("/document-numbering")
def create_docnum(body: DocNumIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    exists = db.query(DocumentNumbering).filter(
        DocumentNumbering.business_id == business_id,
        DocumentNumbering.doc_type == body.doc_type.upper(),
        DocumentNumbering.site_id == body.site_id,
    ).first()
    if exists:
        raise HTTPException(400, "Scheme exists for this doc_type/site")
    r = DocumentNumbering(
        business_id=business_id, doc_type=body.doc_type.upper(), basis=body.basis,
        site_id=body.site_id, prefix=body.prefix, suffix=body.suffix,
        auto_length=body.auto_length, next_seq=body.next_seq, is_active=body.is_active,
    )
    db.add(r); db.commit(); db.refresh(r)
    return {"success": True, "id": r.id}


@router.put("/document-numbering/{scheme_id}")
def update_docnum(scheme_id: int, body: DocNumIn, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(DocumentNumbering).filter(DocumentNumbering.id == scheme_id, DocumentNumbering.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Scheme not found")
    r.basis = body.basis
    r.site_id = body.site_id
    r.prefix = body.prefix
    r.suffix = body.suffix
    r.auto_length = body.auto_length
    r.next_seq = body.next_seq
    r.is_active = body.is_active
    db.commit()
    return {"success": True, "id": r.id}


@router.delete("/document-numbering/{scheme_id}")
def delete_docnum(scheme_id: int, db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    r = db.query(DocumentNumbering).filter(DocumentNumbering.id == scheme_id, DocumentNumbering.business_id == business_id).first()
    if not r:
        raise HTTPException(404, "Scheme not found")
    db.delete(r); db.commit()
    return {"success": True}


@router.get("/document-numbering/preview")
def preview_docnum(doc_type: str, site_id: Optional[str] = None,
                   db: Session = Depends(get_db), business_id: str = Depends(current_business_id)):
    dt = doc_type.upper()
    q = db.query(DocumentNumbering).filter(DocumentNumbering.business_id == business_id,
                                           DocumentNumbering.doc_type == dt,
                                           DocumentNumbering.is_active == True)
    scheme = None
    if site_id:
        scheme = q.filter(DocumentNumbering.site_id == site_id).first()
    if not scheme:
        scheme = q.filter(DocumentNumbering.site_id.is_(None)).first()
    if not scheme:
        raise HTTPException(404, f"No active scheme for {dt}")
    seq = int(scheme.next_seq or 1)
    length = int(scheme.auto_length or 4)
    fy = _fy_label()
    prefix = (scheme.prefix or "").replace("{FY}", fy)
    suffix = (scheme.suffix or "").replace("{FY}", fy)
    return {
        "doc_type": dt, "next_number": f"{prefix}{str(seq).zfill(length)}{suffix}",
        "next_seq": seq, "auto_length": length, "prefix": prefix, "suffix": suffix,
    }
