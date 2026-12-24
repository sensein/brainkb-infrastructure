"""Set up the sandbox's graph server with the QLever stack: QLever, the BrainKB
Storage API in front of it, PostgreSQL with its backups, and pgAdmin
(sensein/qlever_database).

Run through deploy.py, which picks this file for the graph server when tofu
gives it a PostgreSQL port (graph_postgres_port). Safe to re-run.

    BRAINKB_ENV=sandbox pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph
    ... --data storage_ref=my-branch       # a branch of sensein/qlever_database (default main)

Secrets come from SSM, kind "graph" (pyinfra/push-secrets.py graph ...):

    QLEVER_ACCESS_TOKEN        QLever's own token (the Storage API uses it)
    ADMIN_PASSWORD             the Storage API's first admin
    POSTGRES_PASSWORD          PostgreSQL's superuser
    BRAINKB_DB_PASSWORD        the BrainKB database user (the app server's DB_PASSWORD)
    PGADMIN_DEFAULT_PASSWORD   optional: with it, pgAdmin runs (this server only, port 5051)
    STORAGE_REPO_TOKEN         optional: a GitHub token that can read sensein/qlever_database
                               while that repository is private

See pyinfra/README.md, "Graph server (QLever)".
"""

import io
import sys
from pathlib import Path

from pyinfra import host
from pyinfra.facts.hardware import Memory
from pyinfra.operations import files, server

sys.path.insert(0, str(Path(host.data.repo_root) / "pyinfra"))
from deploy_common import (  # noqa: E402
    AWS_REGION, BACKUP_CRON, BACKUP_PREFIX, INFRA_DIR, INFRA_URL, STORAGE_DIR, STORAGE_URL, WORKSPACE,
    check_out, host_basics, install_monitoring_agent, load_secrets, local_commit, mount_data_volume,
)

DATA_BUCKET = host.data.get("data_bucket_name")
VOLUME_ID = host.data.data_volume_id
API_PORT = host.data.graph_port
POSTGRES_PORT = host.data.graph_postgres_port
STORAGE_REF = host.data.get("storage_ref", "main")

# The data volume keeps the mount point it has had since Oxigraph ran here, so
# a server that already exists needs no remount. An old Oxigraph store in
# /data/oxigraph/store is left alone.
MOUNT_POINT = "/data/oxigraph"
DATA_DIR = f"{MOUNT_POINT}/qlever-stack"

secrets = load_secrets("graph")
REQUIRED = ["QLEVER_ACCESS_TOKEN", "ADMIN_PASSWORD", "POSTGRES_PASSWORD", "BRAINKB_DB_PASSWORD"]
missing = [key for key in REQUIRED if not secrets.get(key)]
if missing:
    raise SystemExit(f"Missing in the graph secrets: {', '.join(missing)}. See pyinfra/qlever.py.")
PGADMIN = bool(secrets.get("PGADMIN_DEFAULT_PASSWORD"))
REPO_TOKEN = secrets.get("STORAGE_REPO_TOKEN")

# Memory: QLever 40% of the server (a third of that as its cache), PostgreSQL
# up to 25%. On 16 GB: QLever 6G with a 2G cache, PostgreSQL 4g. The rest is
# for the API, the OS and the page cache. Start here and adjust from the
# monitoring.
total_gb = int(host.get_fact(Memory) / 1024)
qlever_gb = max(2, int(total_gb * 0.4))
postgres_gb = max(2, int(total_gb * 0.25))

settings = {
    "COMPOSE_FILE": f"docker-compose.yml:{INFRA_DIR}/sandbox/graph/docker-compose.qlever.yml",
    "COMPOSE_PROFILES": "pgadmin" if PGADMIN else "",
    "GRAPH_DATA_DIR": DATA_DIR,
    "API_PORT": str(API_PORT),
    "QLEVER_BIND": "127.0.0.1",
    "POSTGRES_BIND": "0.0.0.0",
    "POSTGRES_PORT": str(POSTGRES_PORT),
    "QLEVER_MEMORY": f"{qlever_gb}G",
    "QLEVER_CACHE": f"{max(1, qlever_gb // 3)}G",
    "QLEVER_INDEX_MEMORY": f"{max(1, qlever_gb // 2)}G",
    "PG_MEMORY_LIMIT": f"{postgres_gb}g",
    "PG_SHARED_BUFFERS": f"{max(256, postgres_gb * 256)}MB",
    "PG_EFFECTIVE_CACHE_SIZE": f"{max(1, postgres_gb // 2)}GB",
    # PostgreSQL's backups: changes continuously, a full copy daily. The
    # server's role may write postgres/ in the data bucket (tofu iam.tf).
    **({"PG_BACKUP_URI": f"s3://{DATA_BUCKET}/postgres", "PG_BACKUP_S3_REGION": AWS_REGION} if DATA_BUCKET else {}),
    **{key: value for key, value in secrets.items() if key != "STORAGE_REPO_TOKEN"},
}
stack_env = "# Written by pyinfra/qlever.py.\n" + "".join(f"{k}={v}\n" for k, v in settings.items())


# ---- Host and data volume --------------------------------------------------

host_basics(swap_gb=2)
mount_data_volume(VOLUME_ID, MOUNT_POINT, "oxigraph-data")
server.shell(
    name=f"Create the stack's folders in {DATA_DIR}",
    commands=[
        f"mkdir -p {DATA_DIR}/index {DATA_DIR}/api {DATA_DIR}/postgres {DATA_DIR}/pgadmin",
        # pgAdmin runs as user 5050 and writes its own settings there.
        f"chown 5050:5050 {DATA_DIR}/pgadmin",
    ],
    _sudo=True,
)

# ---- Code and settings -----------------------------------------------------
# The infrastructure repo for the compose addition and the export script; the
# Storage stack from its own repository.

if REPO_TOKEN:
    # While sensein/qlever_database is private: git reads the token from a
    # file only ubuntu can read, so it is in no command line or log.
    files.put(
        name="Write the token for reading sensein/qlever_database",
        src=io.StringIO(REPO_TOKEN + "\n"),
        dest=f"{WORKSPACE}/.storage-repo-token",
        mode="600",
    )
    server.shell(
        name="Use that token for sensein/qlever_database only",
        commands=[
            "git config --global credential.https://github.com/sensein/qlever_database.git.helper "
            f"'!f() {{ echo username=x-access-token; echo password=$(cat {WORKSPACE}/.storage-repo-token); }}; f'",
            "git config --global credential.useHttpPath true",
        ],
    )

check_out([
    (INFRA_URL, INFRA_DIR, local_commit()),
    (STORAGE_URL, STORAGE_DIR, STORAGE_REF),
])

files.put(
    name="Write the Storage stack's .env",
    src=io.StringIO(stack_env),
    dest=f"{STORAGE_DIR}/.env",
    mode="600",
)

# ---- Start and check -------------------------------------------------------

server.shell(
    name="Stop Oxigraph and its nginx if they still run here (their data stays on the volume)",
    commands=[
        "for c in brainkb-oxigraph-nginx-sandbox brainkb-oxigraph-sandbox; do "
        "docker ps -aq -f name=^$c$ | grep -q . && docker rm -f $c >/dev/null || true; done",
    ],
    _sudo=True,
)

server.shell(
    name="Build and start QLever, the Storage API, PostgreSQL" + (" and pgAdmin" if PGADMIN else ""),
    commands=[f"cd {STORAGE_DIR} && docker compose up -d --build --wait --remove-orphans"],
    _sudo=True,
)
server.shell(
    name="Check the Storage API and PostgreSQL answer, and QLever is not reachable from other servers",
    commands=[
        f"for i in $(seq 1 30); do out=$(curl -sf http://localhost:{API_PORT}/health) && break; sleep 5; done; "
        'echo "$out" | grep -q \'"storage" *: *"ok"\' || { echo "The Storage API is not healthy: $out" >&2; exit 1; }',
        f"cd {STORAGE_DIR} && docker compose exec -T postgres pg_isready -q "
        '|| { echo "PostgreSQL is not ready." >&2; exit 1; }',
        # QLever has no login of its own for reading: its port must be on 127.0.0.1 only.
        f"cd {STORAGE_DIR} && docker compose port qlever 7001 | grep -q '^127\\.0\\.0\\.1:' "
        '|| { echo "QLever\'s port is published beyond this server." >&2; exit 1; }',
    ],
    _sudo=True,
)

# ---- Nightly export --------------------------------------------------------
# The whole graph as N-Quads to backups/ in the data bucket: the copy that any
# RDF store can load. PostgreSQL has its own continuous backups (above).

files.put(
    name="Install brainkb-graph-export",
    src=str(Path(host.data.repo_root) / "sandbox" / "graph" / "qlever" / "export-nquads.sh"),
    dest="/usr/local/bin/brainkb-graph-export",
    mode="755",
    _sudo=True,
)
if DATA_BUCKET:
    backup_script = f"""#!/usr/bin/env bash
# Nightly export of the sandbox's graph (QLever) to S3. Written by pyinfra.
set -euo pipefail
export AWS_DEFAULT_REGION={AWS_REGION}
dest="s3://{DATA_BUCKET}/{BACKUP_PREFIX}/graph-$(date -u +%Y-%m-%d).nq.gz"
tmp="$(mktemp {MOUNT_POINT}/graph-backup.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
/usr/local/bin/brainkb-graph-export {STORAGE_DIR}/.env | gzip -1 > "$tmp"
aws s3 cp --only-show-errors "$tmp" "$dest"
echo "$(date -Is) wrote $dest ($(stat -c %s "$tmp") bytes)"
"""
    files.put(
        name="Install the nightly graph backup script",
        src=io.StringIO(backup_script),
        dest="/usr/local/bin/brainkb-graph-backup",
        mode="755",
        _sudo=True,
    )
    files.put(
        name="Run the graph backup nightly (03:17 UTC)",
        src=io.StringIO(
            "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
            "17 3 * * * root /usr/local/bin/brainkb-graph-backup >> /var/log/brainkb-graph-backup.log 2>&1\n"
        ),
        dest=BACKUP_CRON,
        mode="644",
        _sudo=True,
    )

# ---- Metrics for the monitoring server -------------------------------------

if host.data.get("monitoring"):
    install_monitoring_agent()
