from sqlalchemy import text, Column, Integer, String, Float, DateTime, JSON, Text, Boolean, ForeignKey, Index, Numeric, func, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from ..db.database import Base
import uuid
class Business(Base):
    __tablename__ = "businesses"

    id = Column(String(50), primary_key=True)             # e.g. "BIZ-ONN-001"
    slug = Column(String(50), nullable=False, unique=True, index=True)  # e.g. "onn"
    name = Column(String(200), nullable=False)
    legal_name = Column(String(200), nullable=True)
    gst_no = Column(String(50), nullable=True)
    pan_no = Column(String(50), nullable=True)
    address = Column(Text, nullable=True)
    state = Column(String(50), nullable=True)
    logo_path = Column(String(255), nullable=True)
    status = Column(String(20), default="ACTIVE")          # ACTIVE, SUSPENDED, DELETED
    extra_data = Column(JSON, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())

    __table_args__ = (
        Index('idx_biz_slug', 'slug'),
        Index('idx_biz_status', 'status'),
    )

# ==============================================================
# MODULE 1: MASTER DATA - Parties (Buyers & Suppliers)
# ==============================================================
class Settings(Base):
    __tablename__ = "settings"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=False, index=True)
    config_key = Column(String(100), nullable=False, index=True)
    config_value = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    updated_at = Column(DateTime, onupdate=func.now())
    updated_by = Column(String(100), nullable=True)
    
    __table_args__ = (
        Index('idx_settings_key', 'config_key'),
    )

# ==============================================================
# MODULE 13: USER (Authentication)
# ==============================================================
class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    business_id = Column(String(50), nullable=True, index=True)  # NULL = platform admin
    email = Column(String(255), nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=True)
    role = Column(String(50), default="viewer")
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=True)
    is_active = Column(Boolean, default=True)
    reset_token = Column(String(255), nullable=True)
    reset_token_expiry = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
    last_login = Column(DateTime, nullable=True)
    
    __table_args__ = (
        UniqueConstraint('business_id', 'email', name='uq_user_business_email'),
        Index('idx_user_email', 'email'),
        Index('idx_user_role', 'role'),
    )

# ==============================================================
# MODULE 14: COSTING APPROVALS
# ==============================================================
class PasswordResetOTP(Base):
    __tablename__ = "password_reset_otps"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True, index=True)
    email = Column(String(255), nullable=False, index=True)
    otp_hash = Column(String(255), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        Index('idx_otp_email', 'email'),
        Index('idx_otp_user', 'user_id'),
        Index('idx_otp_expires', 'expires_at'),
    )
