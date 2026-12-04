"""
Idempotently register the 3 demo services and their /health monitored endpoints
in the Governance Engine via its REST API (no direct DB inserts).

Usage:
    $env:MONITORING_ADMIN_TOKEN="..."
    .\\venv\\Scripts\\python.exe register_demo_services.py
"""

import os
import sys

import httpx

GOVERNANCE_URL = os.environ.get("GOVERNANCE_ENGINE_URL", "http://127.0.0.1:8000").rstrip("/")
ADMIN_TOKEN = os.environ.get("MONITORING_ADMIN_TOKEN", "").strip()

DEMO_SERVICES = [
    {
        "name": "order-service",
        "owner": "checkout-team",
        "description": "Demo order orchestrator calling inventory and payment services",
        "base_url": os.environ.get("ORDER_SERVICE_URL", "http://127.0.0.1:8001"),
        "endpoints": [
            {
                "name": "order-health",
                "health_check_path": "/health",
                "method": "GET",
                "timeout_seconds": 3.0,
            }
        ],
    },
    {
        "name": "payment-service",
        "owner": "payments-team",
        "description": "Demo payment processor with /fail and /recover outage toggles",
        "base_url": os.environ.get("PAYMENT_SERVICE_URL", "http://127.0.0.1:8002"),
        "endpoints": [
            {
                "name": "payment-health",
                "health_check_path": "/health",
                "method": "GET",
                "timeout_seconds": 3.0,
            }
        ],
    },
    {
        "name": "inventory-service",
        "owner": "fulfillment-team",
        "description": "Demo inventory reservation service",
        "base_url": os.environ.get("INVENTORY_SERVICE_URL", "http://127.0.0.1:8003"),
        "endpoints": [
            {
                "name": "inventory-health",
                "health_check_path": "/health",
                "method": "GET",
                "timeout_seconds": 3.0,
            }
        ],
    },
]


def main() -> int:
    if not ADMIN_TOKEN:
        print("ERROR: MONITORING_ADMIN_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        existing_services = {
            s["name"]: s for s in client.get(f"{GOVERNANCE_URL}/services").json()
        }
        ep_resp = client.get(f"{GOVERNANCE_URL}/monitoring/endpoints", headers=headers)
        ep_resp.raise_for_status()
        existing_endpoints = {
            (ep["service_id"], ep["url"]) for ep in ep_resp.json()
        }

        for svc in DEMO_SERVICES:
            name = svc["name"]
            if name not in existing_services:
                resp = client.post(
                    f"{GOVERNANCE_URL}/monitoring/register",
                    json=svc,
                    headers=headers,
                )
                resp.raise_for_status()
                created = resp.json()
                existing_services[name] = created["service"]
                print(f"[CREATED] {name} (id={created['service']['id']}) + /health monitoring")
            else:
                sid = existing_services[name]["id"]
                print(f"[EXISTS]  {name} (id={sid})")
                for ep in svc["endpoints"]:
                    full_url = f"{svc['base_url']}{ep['health_check_path']}"
                    if (sid, full_url) not in existing_endpoints:
                        add_resp = client.post(
                            f"{GOVERNANCE_URL}/services/{sid}/monitored-endpoints",
                            json={
                                "service_id": sid,
                                "name": ep["name"],
                                "url": full_url,
                                "method": ep["method"],
                                "timeout_seconds": ep["timeout_seconds"],
                            },
                            headers=headers,
                        )
                        add_resp.raise_for_status()
                        print(f"  + Added monitored endpoint {full_url}")
                    else:
                        print(f"  = Monitored endpoint already exists: {full_url}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
