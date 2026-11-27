"""Verify tests use an isolated SQLite database and run migrations there."""

import os
from pathlib import Path
import sys

from database_fixture import (
    DEVELOPMENT_DATABASE,
    assert_isolated_database_url,
    configure_test_database,
)

sys.path.insert(0, str(DEVELOPMENT_DATABASE.parent))


def run():
    database_path = configure_test_database()
    active_path = assert_isolated_database_url(os.environ["DATABASE_URL"])
    assert active_path == database_path
    assert active_path != DEVELOPMENT_DATABASE

    development_url = "sqlite:///" + DEVELOPMENT_DATABASE.as_posix()
    try:
        assert_isolated_database_url(development_url)
    except ValueError:
        pass
    else:
        raise AssertionError("The test database guard accepted the development database")

    from fastapi.testclient import TestClient
    from sqlalchemy import inspect
    from database import engine
    from main import app

    with TestClient(app):
        columns = {
            column["name"]
            for column in inspect(engine).get_columns("api_logs")
        }
    assert {"trace_id", "source", "request_metadata"} <= columns
    assert Path(engine.url.database).resolve() == active_path
    print("Database isolation PASS: test-only SQLite URL, development DB rejected, telemetry schema present")


if __name__ == "__main__":
    run()
