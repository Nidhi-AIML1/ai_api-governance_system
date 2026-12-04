
# AI-Powered API & Microservice Governance Engine

Microservice systems slowly get out of control: dependencies nobody documented, APIs nobody uses, broken or slow
endpoints, and risky access patterns. This project watches a set of microservices through their API logs, compares what
really happens with what is documented, finds unusual behaviour with machine learning, explains problems with AI, and
shows everything on a dashboard. A scan also runs by itself on a timer.


 API logs --> Monitoring --> Dependency map --> ML anomaly detection --> AI advice --> API governance --> Dashboard


## What it does

| Module | What it does | Main files |
|---|---|---|
| Services and logs | Register services and store every API call (FastAPI, SQLAlchemy, SQLite) | `backend/main.py`, `models.py`, `schemas.py`, `database.py` |
| Monitoring | Average / p95 / p99 response time, error rate, health status, time series, slowest endpoints | `backend/analytics.py`, `traffic_generator.py` |
| Dependency map | Who calls whom, most critical services, circular dependencies, impact analysis (NetworkX) | `backend/graph.py` |
| ML anomaly detection | Isolation Forest on 5-minute windows per service, evaluated against injected problems | `backend/ml.py`, `ml_routes.py`, `evaluate_ml.py` |
| AI recommendations | Likely causes, impact and fixes for each anomaly. Uses the Claude API if a key is set, otherwise rules | `backend/ai_recommender.py`, `ai_routes.py` |
| API governance | Finds undocumented dependencies, architecture drift, unused APIs, broken APIs, undocumented APIs, security risk signals and slow endpoints. Scans automatically | `backend/governance.py`, `governance_routes.py` |
| Dashboard | React and Recharts: overview, monitoring, dependency map, API governance, anomalies with AI advice | `frontend/src/` |
| Deployment | Docker Compose (backend and nginx frontend) and a one-click Windows launcher | `docker-compose.yml`, `start_all.bat` |

### API governance checks

| Check | How it is found |
|---|---|
| Undocumented dependency / architecture drift | Calls seen in the logs that are missing from the documented architecture, and documented calls that never happen |
| Unused APIs | Listed in the API catalog but never called |
| Undocumented (shadow) APIs | Called often but missing from the API catalog |
| Broken APIs | 10% or more server errors, or mostly 404 responses |
| Performance bottlenecks | p95 response time above 500 ms |
| Security risk signals | Bursts of 401/403 responses, and a service calling a sensitive API it is not documented to use |

The security checks are risk signals taken from traffic logs. They are not a vulnerability scanner.
All limits are constants at the top of `backend/governance.py`.

### ML result on the simulated data

Four problems were injected into about 10,000 simulated logs (two payment latency spikes, one inventory error spike,
one slow order service). The model found 4 of 4, with window-level precision of about 96% and recall of about 89%.
These numbers come from simulated data, so real traffic will give different numbers.

## Run it

### Option 1: Live Demo Launcher (`start.bat` — Windows, recommended)

1. Double-click `start.bat` in the project root (`governance-engine/`).
2. It automatically (without restarting already-running services):
   - Starts the **Backend** (`http://127.0.0.1:8000`) with `MONITORING_ADMIN_TOKEN` and `API_LOG_INGEST_TOKEN` (reads `backend/.env` if present, or uses local demo defaults).
   - Waits for the backend and registers the 3 demo services idempotently via `backend/register_demo_services.py`.
   - Starts the **Demo Services** (`order-service` on `8001`, `payment-service` on `8002`, `inventory-service` on `8003`), which send one real `POST /order` call every 10 seconds so **Total requests** keeps updating.
   - Starts the **Frontend** (`http://127.0.0.1:5173`) and opens the dashboard in your browser.
3. On the **Overview** page:
   - Use **Demo Controls** (**Fail Payment** / **Recover Payment**) to trigger a real `503` outage on `payment-service` and watch the PASS/FAIL table, failure alert popup, dependency impact (`order-service`), incident history, and service uptime % update.
   - Enter your `MONITORING_ADMIN_TOKEN` on **Monitoring**, **API Governance**, or **Anomalies and AI** when running manual admin operations (`Refresh` live probe, `Run scan now`, `Train Model`, `Detect Anomalies`).

### Option 2: Basic Two-Process Launcher (`start_all.bat`)

Double-click `start_all.bat` to start only the backend (`8000`) and frontend (`5173`) without the 3 demo microservices. Keep both windows open while using the app.

### Option 3: Docker

Install Docker Desktop, then double-click `run_docker.bat` (or run `docker compose up --build -d`).

- Dashboard: http://localhost:8080
- API docs: http://localhost:8000/docs
- Stop: `stop_docker.bat`

The database lives in a Docker volume. On the first start it is copied from `backend/governance.db`.
Run `docker compose down -v` to go back to that original copy.

### Option 4: Manual


cd backend
python -m venv venv
venv\Scripts\activate            (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
uvicorn main:app --reload


In a second terminal:


cd frontend
npm install
npm run dev


## First-time data

0. **One-command presentation baseline (recommended for demos):**
   ```
   cd backend
   .\venv\Scripts\python.exe seed_presentation.py
   ```
   This resets and populates `backend/governance.db` with 6 microservices, realistic `ingested` trace-backed traffic, 4 injected anomaly windows, a trained Isolation Forest model in `backend/models_store/`, initial AI recommendations, a governance scan, and `/health` monitored endpoints for the 3 live demo services.
1. Register one or more services with `POST /services`. Running `python traffic_generator.py` (in `backend`) adds 20 clearly labelled simulated requests across the registered services. To create the legacy fixed sample dataset explicitly, run `python traffic_generator.py --seed-sample`; `--reset` retains its existing reset-and-seed behavior. Generated events are stored in the existing `api_logs` table and are not executed against service endpoints.
2. In http://127.0.0.1:8000/docs run `POST /ml/train`, then `POST /ml/detect`.
3. Open the dashboard, go to API Governance and press "Set up demo data". This creates the API catalog, the documented
   architecture and a little extra simulated traffic with realistic problems. "Remove demo data" undoes it.

To demonstrate updates without executing operations against an external service, run `python traffic_generator.py`
from `backend`, or run `POST http://127.0.0.1:8000/demo/traffic?count=20` from the API docs (or PowerShell). These
persist simulated successes and failures across registered services in the existing `api_logs` table. Generated rows
are marked `source=simulated`; this is not production telemetry. Then press the dashboard's
Refresh button: it reloads persisted analytics only. It does not run monitoring, ML training/detection,
or governance scans; use the explicit ML, monitoring, and governance actions for those workflows.
Dashboard, analytics, graph, ML,
governance, AI, docs, and health-check requests are excluded from business traffic tracking.

The governance scan then runs by itself every 15 minutes (`GOVERNANCE_SCAN_MINUTES` changes this,
`GOVERNANCE_AUTOSCAN=0` switches it off).

## Use the Claude API (optional)

Without a key the AI advice still works with rules. To use Claude, copy `backend/.env.example` to `backend/.env` and put
your key in `ANTHROPIC_API_KEY=`. Never share the key or commit `.env`.

## Ingest request events

`POST /logs` requires a bearer token. Set `API_LOG_INGEST_TOKEN` in the backend environment before starting the
server, and send `Authorization: Bearer <token>` with each request. In Docker, put the variable in `backend/.env`;
for a local Windows terminal, set it before running `run_backend.bat`. Requests are limited to 16 KiB and 60 events
per client IP per minute. The token must be configured or ingestion stays disabled. The API assigns
`source=ingested`; clients cannot choose the source. Existing records without reliable provenance remain
`source=legacy`.

## Configure real endpoint monitoring

Refresh only probes endpoints explicitly configured for registered services. Existing service records do not contain
health-check URLs, so the dashboard shows a configuration message until endpoints are added. Configure
`MONITORING_ADMIN_TOKEN` on the backend, then enter that token in the Monitoring page. The token is held in the
browser session and is required to add or update endpoint configuration and to trigger a monitoring cycle.
The same `MONITORING_ADMIN_TOKEN` protects ML training/detection and governance scan/seed/remove operations.

The Monitoring page accepts an absolute HTTP(S) URL, a display name, a bounded timeout, and `GET` or `HEAD`.
State-changing methods and request bodies are not supported. Redirects are not followed. Optional target bearer
credentials are referenced by environment variable name (for example `MONITORING_TARGET_TOKEN_ORDERS`); the secret
itself is never stored in the database, and the variable must be set on the backend before saving the configuration.
Monitoring uses at most `MONITORING_MAX_WORKERS` concurrent checks (default 4, maximum 8).

Each completed cycle persists one `api_logs` row per enabled endpoint with `source=monitoring`, its cycle and
configured-endpoint identifiers, HTTP status, response time, and timestamp. HTTP timeouts are recorded as status 598
and connection errors as 599; details and outcome category are kept in request metadata. Real monitoring counts and
history are displayed separately from legacy, ingested, runtime, and simulated traffic. When zero endpoints are
configured, Refresh records an empty cycle and does not fabricate results or send requests.

## Main endpoints

| Area | Endpoints |
|---|---|

| Services and logs | `POST/GET /services`, `POST/GET /logs` |
| Real monitoring | `POST /services/{id}/monitored-endpoints`, `PUT /monitoring/endpoints/{id}`, `POST /monitoring/run`, `GET /monitoring/latest`, `GET /monitoring/endpoints/{id}/history` |
| Live dashboard and safe demo traffic | `POST /dashboard/refresh`, `POST /demo/traffic?count=20` |
| Analytics | `GET /analytics/summary`, `/analytics/health`, `/analytics/data-range`, `/analytics/services/{id}/stats`, `/endpoints`, `/timeseries` |
| Graph | `GET /graph`, `/graph/critical`, `/graph/cycles`, `/graph/impact/{id}` |
| ML | `POST /ml/train`, `POST /ml/detect`, `GET /ml/anomalies`, `GET /ml/model-info` |
| AI | `GET /ai/status`, `POST /ai/recommend/{id}`, `POST /ai/recommend-top`, `GET /ai/recommendations` |
| Governance | `GET /governance/status`, `/governance/report`, `/governance/scans`, `POST /governance/scan`, `POST/DELETE /governance/seed-demo` |

## Tests

cd backend
python run_tests.py


This runs every file in `backend/tests/` and prints PASS or FAIL for each.

## Project structure


governance-engine/
  backend/            FastAPI app, database, ML, AI, governance, tests
  frontend/           React dashboard (Vite)
  docker-compose.yml  runs backend and frontend together
  start_all.bat       one-click launcher (Windows)
  run_docker.bat      start with Docker
  stop_docker.bat     stop Docker


## Tech stack

Python, FastAPI, SQLAlchemy, SQLite, NetworkX, scikit-learn (Isolation Forest), pandas, Claude API,
React, Vite, Recharts, Docker, nginx.

## Architecture & Presentation Demo

```text
Demo Microservices (8001–8003) ──(POST /logs + X-Trace-ID)──▶ FastAPI Backend (8000) ──▶ SQLite (governance.db)
                                                                      │
          ┌────────────────────┬──────────────────────┬───────────────┴──────┬───────────────────┐
          ▼                    ▼                      ▼                      ▼                   ▼
     Monitoring           Analytics &             ML Detection           AI Advisor         API Governance
   (15s /health)       Dependency Graph        (Isolation Forest)     (Claude / Rules)     (15m Auto-Scan)
          └────────────────────┴──────────────────────┴──────────────────────┴───────────────────┘
                                                      │
                                                      ▼
                                        React Dashboard (5173)
```

- **Local Demo Admin Token** (set by `start.bat`): `local-demo-admin-token`
- **Reset Demo Baseline**: `cd backend && .\venv\Scripts\python.exe seed_presentation.py`
- **CI Pipeline**: `.github/workflows/ci.yml` runs all backend tests and builds the frontend on every push to `main`.
