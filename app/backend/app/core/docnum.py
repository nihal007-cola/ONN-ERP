"""Document Numbering Scheme generator (Ginesys-style).

next_doc_number(db, business_id, doc_type, site_id=None) -> formatted number string
Looks up the DocumentNumbering row (SITE basis first if site_id given, else ORG),
increments next_seq atomically (row-level; caller's transaction), and formats:
  prefix + zero-padded seq(auto_length) + suffix
Includes fiscal-year segment? Kept optional: if prefix contains {FY} we substitute.
"""
from __future__ import annotations

from datetime import datetime
from sqlalchemy.orm import Session


def _fy_label(dt: datetime | None = None) -> str:
    now = dt or datetime.now()
    start_year = now.year if now.month >= 4 else now.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def next_doc_number(db: Session, business_id: str, doc_type: str, site_id: str | None = None) -> str:
    from ..models.master import DocumentNumbering
    dt = (doc_type or "").upper()
    # prefer a SITE-specific scheme when site_id is given and exists
    scheme = None
    if site_id:
        scheme = (db.query(DocumentNumbering)
                    .filter(DocumentNumbering.business_id == business_id,
                            DocumentNumbering.doc_type == dt,
                            DocumentNumbering.site_id == site_id,
                            DocumentNumbering.is_active == True)
                    .first())
    if not scheme:
        scheme = (db.query(DocumentNumbering)
                    .filter(DocumentNumbering.business_id == business_id,
                            DocumentNumbering.doc_type == dt,
                            DocumentNumbering.site_id.is_(None),
                            DocumentNumbering.is_active == True)
                    .first())
    if not scheme:
        # fallback: any active scheme for the doc type
        scheme = (db.query(DocumentNumbering)
                    .filter(DocumentNumbering.business_id == business_id,
                            DocumentNumbering.doc_type == dt,
                            DocumentNumbering.is_active == True)
                    .first())
    if not scheme:
        # last-resort default: DOC-0001
        return f"{dt}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    seq = int(scheme.next_seq or 1)
    length = int(scheme.auto_length or 4)
    prefix = (scheme.prefix or "")
    suffix = (scheme.suffix or "")
    fy = _fy_label()
    prefix = prefix.replace("{FY}", fy)
    suffix = suffix.replace("{FY}", fy)
    number = f"{prefix}{str(seq).zfill(length)}{suffix}"
    scheme.next_seq = seq + 1
    db.flush()
    return number
