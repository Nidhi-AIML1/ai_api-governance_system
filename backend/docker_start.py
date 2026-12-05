"""
Container entrypoint for Render and Docker Compose:
1. Initializes writable DATA_DIR (copying seed DB only if bundled; otherwise starts empty).
2. Creates tables and idempotently registers the 3 demo services + /health endpoints.
3. Trains initial ML model only if enough logs already exist (skips safely on empty DB).
4. Launches demo_services.py (ports 8001-8003) once inside the same container.
5. Starts uvicorn on 0.0.0.0:$PORT and cleans up demo_services on shutdown.
"""

import os
import shutil
import socket
import subprocess
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
PORT = int(os.environ.get("PORT", "8000"))
SEED_DB = os.environ.get("SEED_DB", os.path.join(APP_DIR, "governance.db"))

os.makedirs(DATA_DIR, exist_ok=True)
db_path = os.path.join(DATA_DIR, "governance.db")
if not os.path.exists(db_path):
    if os.path.exists(SEED_DB):
        shutil.copyfile(SEED_DB, db_path)
        print("[start] Database copied from the image (first run).", flush=True)
    else:
        print("[start] No seed database found. Starting with an empty database.", flush=True)

os.chdir(DATA_DIR)
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///" + os.path.abspath(db_path).replace("\\", "/"),
)
models_dir = os.path.join(DATA_DIR, "models_store")
os.makedirs(models_dir, exist_ok=True)
os.environ.setdefault("MODEL_STORAGE_DIR", models_dir)
sys.path.insert(0, APP_DIR)

import main  # noqa: E402  (creates SQLite tables)
import ml  # noqa: E402
from database import SessionLocal  # noqa: E402
from register_demo_services import ensure_demo_services_registered  # noqa: E402


def _port_is_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _bootstrap_database() -> None:
    db = SessionLocal()
    try:
        if os.environ.get("AUTO_REGISTER_DEMO_SERVICES", "1") != "0":
            reg = ensure_demo_services_registered(db)
            print(
                f"[start] Demo services ready (created {reg['created_services']} services, "
                f"{reg['created_endpoints']} endpoints).",
                flush=True,
            )
        if not ml.is_model_trained():
            try:
                info = ml.train_and_save_model(db)
                print(f"[start] ML model trained on {info['windows_count']} windows.", flush=True)
            except Exception as exc:
                print("[start] ML model not trained:", exc, flush=True)
    finally:
        db.close()


_bootstrap_database()

demo_proc = None
order_port = int(os.environ.get("ORDER_SERVICE_PORT", "8001"))
if os.environ.get("RUN_DEMO_SERVICES", "1") != "0" and not _port_is_open("127.0.0.1", order_port):
    demo_env = os.environ.copy()
    demo_env["GOVERNANCE_ENGINE_URL"] = (
        demo_env.get("GOVERNANCE_ENGINE_URL") or f"http://127.0.0.1:{PORT}"
    )
    demo_proc = subprocess.Popen(
        [sys.executable, os.path.join(APP_DIR, "demo_services.py")],
        cwd=APP_DIR,
        env=demo_env,
    )
    print(f"[start] Demo services launched in container (backend -> 127.0.0.1:{PORT}).", flush=True)

import uvicorn  # noqa: E402

try:
    print(f"[start] Server starting on port {PORT}", flush=True)
    uvicorn.run(main.app, host="0.0.0.0", port=PORT)
finally:
    if demo_proc is not None and demo_proc.poll() is None:
        demo_proc.terminate()
        try:
            demo_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            demo_proc.kill()
