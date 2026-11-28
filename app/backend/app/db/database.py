from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from ..core.config import settings

engine = create_engine(
    settings.database_url,
    pool_size=10, max_overflow=20, pool_pre_ping=True,
    pool_recycle=1800, pool_timeout=30, echo=False, future=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    from .. import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    print("Database initialized with all tables")
