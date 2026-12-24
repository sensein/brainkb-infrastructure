"""Set up the sandbox's monitoring server: Prometheus and Grafana from sensein/monitor-braibkb-services.

Run through deploy.py, which picks this file for the server in the inventory's `monitoring` group
(enable_monitoring_server in tofu). Safe to re-run; it also deploys new versions of the monitoring repo.

    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit monitoring
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit monitoring --data monitoring_ref=my-branch

What it sets up, without anything to click:
  - the services to watch (the BrainKB website, user-management, the query service, the graph server),
    each with its health check and metrics endpoints, in a registry file. Admins see them on /manage and
    can add more there, or switch any of them on or off the public status page;
  - Grafana's data sources (Prometheus), and the dashboards;
  - sign-in through BrainKB's user-management on this sandbox (app.py lets it in);
  - the public status page.

Secrets (SSM, /brainkb/sandbox/monitoring/):
  GRAFANA_ADMIN_PASSWORD  required: the built-in admin account (/login?local=1) and the deploy's own calls
  SUPER_ADMINS            optional: emails that are monitoring super admins even without a BrainKB role
See pyinfra/README.md, "Monitoring".
"""

import io
import json
import sys
from pathlib import Path

from pyinfra import host
from pyinfra.operations import files, server

sys.path.insert(0, str(Path(host.data.repo_root) / "pyinfra"))
from deploy_common import (  # noqa: E402
    MONITOR_DIR, MONITOR_URL, check_out, host_basics, load_secrets, monitor_ref, mount_data_volume,
)

MON = host.data.monitoring              # this server (tofu output pyinfra.monitoring)
APP_HOSTNAME = host.data.app_hostname   # test.brainkb.org
APP_IP = host.data.app_private_ip
GRAPH = host.data.get("graph")          # the graph server, or None

DATA_DIR = "/data/monitoring"
REGISTRY_DIR = f"{DATA_DIR}/registry.d"
STACK_DIR = f"{MONITOR_DIR}/stack"
PUBLIC_URL = f"https://{MON['hostname']}"
AUTH_URL = f"https://usermanagement.{APP_HOSTNAME}"   # BrainKB user-management on this sandbox

secrets = load_secrets("monitoring")
if not secrets.get("GRAFANA_ADMIN_PASSWORD"):
    raise RuntimeError(
        "GRAFANA_ADMIN_PASSWORD is missing from the monitoring secrets. Set one with: "
        "pyinfra/push-secrets.py monitoring --set GRAFANA_ADMIN_PASSWORD  (e.g. openssl rand -hex 24)"
    )

# ---- What to watch -------------------------------------------------------------
# Health checks go to the public hostnames, as a visitor would see them; metrics come from each server's
# agent over the private network. public: shown on the public status page (admins can change it on /manage).

SERVICES = [
    {
        "id": "website", "name": "BrainKB website", "description": f"https://{APP_HOSTNAME}",
        "health_url": f"https://{APP_HOSTNAME}/", "probe_module": "http_2xx", "public": True,
        # The app server's host and its containers (the backend, PostgreSQL, ...)
        "targets": {"node": f"{APP_IP}:9100", "containers": f"{APP_IP}:9102",
                    # the UI's Node.js process (brainkb-ui src/app/api/metrics)
                    "app": f"{APP_IP}:3000"},
        "app_metrics_path": "/api/metrics",
    },
    {
        "id": "user-management", "name": "User management", "description": "Sign-in and accounts",
        "health_url": f"https://usermanagement.{APP_HOSTNAME}/api/auth/providers", "probe_module": "http_2xx",
        "public": True,
        # requests per route (BrainKB core/metrics.py); the load balancer keeps /metrics from the public
        "targets": {"app": f"{APP_IP}:8004"},
    },
    {
        "id": "query-service", "name": "Query service", "description": "Knowledge graph queries",
        "health_url": f"https://queryservice.{APP_HOSTNAME}/docs", "probe_module": "http_2xx", "public": True,
        "targets": {"app": f"{APP_IP}:8010"},
    },
]
# With PostgreSQL on the graph server (tofu graph_postgres_port), the graph server runs QLever behind the
# Storage API and the app server has no database of its own.
STORAGE = bool((GRAPH or {}).get("postgres_port"))
if not STORAGE:
    SERVICES.append({
        # Admins only (not on the public page): the backend's PostgreSQL, checked through postgres-exporter,
        # which must reach the database (pg_up 1); its statistics are the database metrics.
        "id": "postgres", "name": "PostgreSQL", "description": "The backend's database, on the app server",
        "health_url": f"http://{APP_IP}:9187/metrics", "probe_module": "postgres_up", "public": False,
        "targets": {"database": f"{APP_IP}:9187"},
    })
if STORAGE:
    SERVICES.append({
        # The Storage API's /health answers ok only when the API and QLever behind it both work; the API
        # itself needs its PostgreSQL to start.
        "id": "graph-database", "name": "Graph database (QLever)",
        "description": "QLever behind the Storage API, with PostgreSQL, on the graph server",
        "health_url": f"http://{GRAPH['private_ip']}:{GRAPH['port']}/health", "probe_module": "http_2xx",
        "public": True,
        "targets": {"node": f"{GRAPH['private_ip']}:9100", "containers": f"{GRAPH['private_ip']}:9102"},
    })
ENGINE_NAME = "QLever" if (GRAPH or {}).get("engine") == "qlever" else "Oxigraph"
if GRAPH and not STORAGE:
    SERVICES.append({
        # The name says which engine runs: "Graph database (Oxigraph)" or "Graph database (QLever)"
        "id": "graph-database", "name": f"Graph database ({ENGINE_NAME})", "description": f"{ENGINE_NAME} on the graph server",
        # the nginx in front of the graph database asks for a login (401): answering at all means it's up
        "health_url": f"http://{GRAPH['private_ip']}:{GRAPH['port']}/query", "probe_module": "reachable",
        "public": True,
        "targets": {"node": f"{GRAPH['private_ip']}:9100", "containers": f"{GRAPH['private_ip']}:9102"},
    })

# The MCP server: this stack's own on the app server (enable_mcp; health and its metrics port), or one
# outside it (mcp_url; health only).
MCP_URL = (host.data.get("monitoring") or {}).get("mcp_url")
MCP = host.data.get("mcp")
if MCP_URL:
    SERVICES.append({
        "id": "mcp", "name": "BrainKB MCP", "description": f"{MCP_URL} (AI assistant connector)",
        "health_url": f"{MCP_URL.rstrip('/')}/healthz", "probe_module": "http_2xx", "public": True,
        **({"targets": {"app": f"{APP_IP}:{MCP['metrics_port']}"}} if MCP else {}),
    })

# The QLever server outside this stack (tofu qlever_instance_id), on its public IP: the API's health, and
# its metrics agent (9100 host, 9101 the API's requests, 9102 containers), open to this server alone.
QLEVER = (host.data.get("monitoring") or {}).get("qlever")
if QLEVER:
    ip = QLEVER["public_ip"]
    SERVICES.append({
        "id": "qlever", "name": "QLever (Wikidata)", "description": "QLever SPARQL server with Wikidata (qlever_database), outside this stack",
        "health_url": f"http://{ip}/health", "probe_module": "http_2xx", "public": True,
        "targets": {"node": f"{ip}:9100", "app": f"{ip}:9101", "containers": f"{ip}:9102"},
    })

stack_env = "\n".join([
    "# Written by pyinfra/monitoring.py.",
    f"GRAFANA_ADMIN_PASSWORD={secrets['GRAFANA_ADMIN_PASSWORD']}",
    f"GRAFANA_ROOT_URL={PUBLIC_URL}/",
    "GRAFANA_COOKIE_SECURE=true",
    f"MONITORING_DATA={DATA_DIR}",
    "PROMETHEUS_RETENTION=90d",
    "AWS_REGION=us-east-2",
    "REGISTRY_SSM=false",
    f"REGISTRY_DIR={REGISTRY_DIR}",
    # Sign-in through BrainKB: app.py adds this server's callback and the "monitoring" audience to
    # user-management's settings.
    f"BRAINKB_AUTH_URL={AUTH_URL}",
    "SSO_ENABLED=true",
    "GRAFANA_SIGNOUT_URL=/manage/sso/logout",
    f"GRAFANA_USERS={secrets.get('SUPER_ADMINS', '')}",
]) + "\n"


# ---- Host basics and data volume -------------------------------------------------

host_basics(swap_gb=1)
mount_data_volume(MON["data_volume_id"], DATA_DIR, "monitoring-data")

# ---- Code and settings -----------------------------------------------------------

check_out([(MONITOR_URL, MONITOR_DIR, monitor_ref())])

files.put(
    name="Write the monitoring stack's .env",
    src=io.StringIO(stack_env),
    dest=f"{STACK_DIR}/.env",
    mode="600",
)
server.shell(name=f"Create {REGISTRY_DIR}", commands=[f"mkdir -p {REGISTRY_DIR}"], _sudo=True)
files.put(
    name="Register the sandbox's services",
    src=io.StringIO(json.dumps(SERVICES, indent=1) + "\n"),
    dest=f"{REGISTRY_DIR}/sandbox.json",
    mode="644",
    _sudo=True,
)

# ---- Start ------------------------------------------------------------------------
# --force-recreate: the containers mount single files from the checkout, which a new commit replaces.

server.shell(
    name="Build and start Prometheus, Grafana and the gateway",
    commands=[f"cd {STACK_DIR} && docker compose --env-file .env up -d --build --remove-orphans --force-recreate"],
    _sudo=True,
)
server.shell(
    name="Wait for Grafana, then publish the public status page",
    commands=[
        "for i in $(seq 1 60); do curl -fsS http://127.0.0.1:3000/api/health >/dev/null 2>&1 && break; sleep 2; done",
        # The admin password stays in .env: read there, not put on the command line.
        f"cd {STACK_DIR} && set -a && . ./.env && set +a && GRAFANA_URL=http://127.0.0.1:3000 bash grafana/publish_status.sh",
    ],
    _sudo=True,
)
server.shell(
    name="Check the status page and sign-in answer",
    commands=[
        f"code=$(curl -s -o /dev/null -w %{{http_code}} http://127.0.0.1:3000{MON['public_path']}); "
        '[ "$code" = 200 ] || { echo "Status page answered $code." >&2; exit 1; }',
        "code=$(curl -s -o /dev/null -w %{http_code} http://127.0.0.1:3000/login); "
        '[ "$code" = 303 ] || { echo "/login answered $code (expected 303 to BrainKB sign-in)." >&2; exit 1; }',
    ],
)
