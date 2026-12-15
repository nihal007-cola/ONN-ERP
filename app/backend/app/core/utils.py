import secrets
import string
from sqlalchemy.orm import Session
from ..models.master import SequenceCounter

def generate_barcode_and_token(db: Session, business_id: str) -> tuple[str, str]:
    """
    Generates a sequential barcode and a random scan token.
    Format: ONN-{seq} (using the business slug or a short ID if needed)
    """
    # Simple sequence per business
    counter = db.query(SequenceCounter).filter(
        SequenceCounter.business_id == business_id, 
        SequenceCounter.name == "FG_BARCODE"
    ).with_for_update().first()

    if not counter:
        counter = SequenceCounter(business_id=business_id, name="FG_BARCODE", value=1)
        db.add(counter)
    else:
        counter.value += 1
    
    db.flush()
    
    # Format: ONN-BIZID-SEQ (shortened for readability)
    # Example: ONN-1-000001
    # e.g. BIZ-ONN-001 -> ONN
    parts = business_id.replace("BIZ-", "").split("-")
    short_biz = parts[0] if parts and parts[0] else "FG"
    barcode_id = f"ONN-{short_biz}-{counter.value:06d}"
    
    # 16-character hex token (64 bits)
    scan_token = secrets.token_hex(8)
    
    return barcode_id, scan_token
