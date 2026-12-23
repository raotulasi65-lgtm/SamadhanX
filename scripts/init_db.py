"""Initialize the SAMADHANX database schema (SQLite by default, PostgreSQL-compatible)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.database import Base, engine
from backend.migrations import run_migrations
import backend.models  # noqa: F401 - register all SQLAlchemy models


def init_database():
    run_migrations()
    print("Database schema initialized and migrated successfully.")
    print(f"Tables created/verified: {len(Base.metadata.tables)}")


if __name__ == "__main__":
    init_database()
