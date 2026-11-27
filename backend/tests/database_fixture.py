"""Safe SQLite database setup shared by the standalone test scripts."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from sqlalchemy.engine import make_url


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEVELOPMENT_DATABASE = (BACKEND_DIR / "governance.db").resolve()
_owned_directory: Optional[str] = None


def assert_isolated_database_url(database_url: str) -> Path:
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "sqlite" or not parsed.database:
        raise ValueError("Tests require a file-backed SQLite database URL")

    path = Path(parsed.database)
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    else:
        path = path.resolve()

    if path == DEVELOPMENT_DATABASE:
        raise ValueError(
            f"Refusing to run tests against the development database: {DEVELOPMENT_DATABASE}"
        )
    return path


def _cleanup_owned_database() -> None:
    if _owned_directory is None:
        return
    try:
        database_module = sys.modules.get("database")
        if database_module is not None:
            database_module.engine.dispose()
    finally:
        shutil.rmtree(_owned_directory, ignore_errors=True)


def configure_test_database(database_url: Optional[str] = None) -> Path:
    """Set and validate DATABASE_URL before importing backend application modules."""
    global _owned_directory

    if database_url is None:
        database_url = os.environ.get("GOVERNANCE_TEST_DATABASE_URL")

    if database_url is None:
        _owned_directory = tempfile.mkdtemp(prefix="governance-test-")
        database_path = Path(_owned_directory) / "governance-test.db"
        database_url = "sqlite:///" + database_path.as_posix()
        atexit.register(_cleanup_owned_database)

    database_path = assert_isolated_database_url(database_url)
    os.environ["DATABASE_URL"] = database_url
    os.environ["GOVERNANCE_TEST_MODE"] = "1"
    os.environ["GOVERNANCE_AUTOSCAN"] = "0"
    return database_path
