# Presentation & Live Demo Guide

## 1. Before You Start
1. Double-click `start.bat` in the project root (`d:\MiniProject\ai_api-governance_system`).
   - Starts Demo Services (`8001` `order-service`, `8002` `payment-service`, `8003` `inventory-service`).
   - Starts FastAPI Backend (`http://127.0.0.1:8000`).
   - Starts React Dashboard (`http://127.0.0.1:5173`) and opens your browser.
2. Keep the local demo admin token ready:
   - `local-demo-admin-token`
3. Enter `local-demo-admin-token` once on **Monitoring**, **API Governance**, or **Anomalies and AI** (stored in browser `sessionStorage`).
4. To reset the database and ML model back to a clean baseline before a session:
   ```powershell
   cd backend
   .\venv\Scripts\python.exe seed_presentation.py
   ```

---

## 2. 8-Minute Live Demo Flow
1. **Overview**:
   - Point out `All APIs healthy (3/3)` (`PASS`) and `Total requests` updating every 10 seconds from live `POST /order` calls.
   - Click **Fail Payment** -> **Refresh** (or wait ~15s). Show the status banner turning red, **Service Failure Alert** popup (`Affected callers: order-service`), and the **Ongoing** incident row.
   - Click **Recover Payment** -> **Refresh**. Show recovery to `PASS` and the **Recovered** incident with duration.
2. **Monitoring**:
   - Show **Service Uptime %**, **Service health** (`Healthy` / `Warning` / `Critical`), **Response time & errors over time** (red lines mark ML anomalies), and **Slowest endpoints**.
3. **Dependencies**:
   - Explain trace-backed edge discovery (`X-Trace-ID` + `X-Caller-Service`).
   - Click `payment-service` to show upstream blast radius (`order-service`) and **Most critical services** ranking.
4. **API Governance**:
   - Show Governance Score, Architecture Drift %, the 6 check categories (`dependency_drift`, `unused_api`, `broken_api`, `undocumented_api`, `security`, `performance`), **Documented vs real architecture**, and **API inventory**.
5. **Anomalies and AI**:
   - Show Isolation Forest status (`5-minute` windows, `ServiceAwareScaler`), **View Detection History** (`DetectionRun` audit records), and expand an anomaly to show **AI Recommendations** (Claude API when `ANTHROPIC_API_KEY` is set, with automatic rule-based fallback).

---

## 3. Suggested Team Role Split
- **Member 1**: Telemetry ingestion (`POST /logs`, Bearer auth, rate limit), live `/health` monitoring, and Overview outage demo.
- **Member 2**: Analytics (`p95`/`p99`, health thresholds) and NetworkX Dependency Graph (cycles, blast radius).
- **Member 3**: ML Anomaly Detection (`ServiceAwareScaler`, `IsolationForest`, immutable `DetectionRun`) and AI Recommender.
- **Member 4**: Autonomous API Governance (6 checks, drift score), Docker Compose, CI pipeline, and automated test suite.
