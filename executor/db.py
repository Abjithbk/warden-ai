import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def normalize_url(url: str) -> str:
    """Supabase gives postgresql://, SQLAlchemy needs the driver name in the scheme."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str | None = None) -> Engine:
    raw = url or os.environ["DATABASE_URL"]
    return create_engine(normalize_url(raw), pool_pre_ping=True, pool_size=3, max_overflow=2)