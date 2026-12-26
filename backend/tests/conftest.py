import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Provide a strong test-only SECRET_KEY and an isolated SQLite database
# BEFORE app.core.config.get_settings() or app.core.database are imported.
os.environ.setdefault(
    "SECRET_KEY", "test-only-secret-key-at-least-64-chars-long-for-pytest-suite-2026"
)
# Only used inside the isolated temporary pytest SQLite database.
os.environ.setdefault("NEXUSOPS_BOOTSTRAP_ADMIN_PASSWORD", "admin")

_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="nexusops-pytest-"))
_TEST_DB_PATH = _TEST_DB_DIR / "nexusops_test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH}"

atexit.register(lambda: shutil.rmtree(_TEST_DB_DIR, ignore_errors=True))

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _migrate_isolated_test_db():
    """Ensure the isolated pytest SQLite database has all Alembic migrations applied."""
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(alembic_cfg, "head")
    from app.core.database import SessionLocal
    from app.core.init_db import init_db

    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
    yield
