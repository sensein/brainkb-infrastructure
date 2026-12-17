"""Set up the sandbox's graph server: Oxigraph or QLever, and the nginx in front of it.

Run through deploy.py, which picks this file for the server in the
inventory's `graph` group (enable_graph_server in tofu). Safe to re-run.
The engine is tofu's graph_engine ("oxigraph" or "qlever"); both answer the
backend the same way, so only this server changes when it switches.

    # The first time: load the graph from a backup in S3.
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph --data load_backup=latest
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph --data load_backup=graph-2026-12-15.nq.gz

    # After switching graph_engine: copy the graph from the engine used until now.
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph --data load_backup=oxigraph
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph --data load_backup=qlever

load_backup only loads into an empty store, and stops otherwise; with
--data replace_graph=true it moves the store's current data aside on the same
volume (<dir>.before-<time>) and loads anyway. See pyinfra/README.md, "Graph
server".
"""

import hashlib
import io
import sys
from pathlib import Path

from pyinfra import host
from pyinfra.facts.hardware import Memory
from pyinfra.operations import files, server

sys.path.insert(0, str(Path(host.data.repo_root) / "pyinfra"))
from deploy_common import (  # noqa: E402
    BACKEND_DIR, BACKEND_URL, BACKUP_PREFIX, GRAPH_ENGINES, INFRA_DIR, INFRA_URL, OXIGRAPH_CONTAINER,
    QLEVER_CONTAINER, check_out, graph_credentials, host_basics, install_backup, install_graph_count,
    install_graph_metrics, install_monitoring_agent, local_commit,
)

DATA_BUCKET = host.data.get("data_bucket_name")
VOLUME_ID = host.data.data_volume_id  # vol-0123...
GRAPH_PORT = host.data.graph_port
ENGINE = host.data.get("graph_engine") or "oxigraph"
LOAD_BACKUP = host.data.get("load_backup")  # "latest", a file name in backups/, the other engine, or None
REPLACE = str(host.data.get("replace_graph", "")).lower() in ("true", "1", "yes")

if ENGINE not in GRAPH_ENGINES:
    raise SystemExit(f"graph_engine is {ENGINE!r}; it must be one of {', '.join(GRAPH_ENGINES)} (tofu).")
if LOAD_BACKUP == ENGINE:
    raise SystemExit(f"load_backup={LOAD_BACKUP} copies from the other engine, but {ENGINE} is the one in use.")

# The data volume is mounted here (the name is from before QLever; renaming
# the mount of a live volume isn't worth it). Each engine has a directory of
# its own inside it, so switching back finds the other's data as it was, and
# the filesystem's lost+found is in neither's way.
MOUNT_POINT = "/data/oxigraph"
STORE_DIR = f"{MOUNT_POINT}/store"   # Oxigraph
QLEVER_DIR = f"{MOUNT_POINT}/qlever"  # QLever's index and its persisted updates
# On Nitro instances an EBS volume is an NVMe device; its stable name
# carries the volume ID without the dash.
DEVICE = f"/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_{VOLUME_ID.replace('-', '')}"

COMPOSE_DIR = f"{INFRA_DIR}/sandbox/graph"
COMPOSE = {
    "oxigraph": f"cd {COMPOSE_DIR} && docker compose -f docker-compose.yml",
    "qlever": f"cd {COMPOSE_DIR} && docker compose -f docker-compose.qlever.yml",
}
CONTAINER = {"oxigraph": OXIGRAPH_CONTAINER, "qlever": QLEVER_CONTAINER}
DATA_DIR = {"oxigraph": STORE_DIR, "qlever": QLEVER_DIR}
OTHER = next(e for e in GRAPH_ENGINES if e != ENGINE)

# The engine gets the server's memory less 3 GB for the OS, nginx and the
# page cache's minimum (at least 3 GB): 13g on a 16 GB server, 3g on 4 GB.
MEM_GB = max(3, int(host.get_fact(Memory) / 1024) - 3)
MEM_LIMIT = f"{MEM_GB}g"

graph_user, graph_password = graph_credentials()
# QLever's own token for updates. nginx adds it after the login, so it never
# leaves this server; derived from the login so there's no extra secret.
qlever_token = hashlib.sha256(f"brainkb-qlever:{graph_password}".encode()).hexdigest()
graph_env = "\n".join([
    "# Written by pyinfra/graph.py.",
    f"GRAPH_PORT={GRAPH_PORT}",
    f"BACKEND_REPO_PATH={BACKEND_DIR}",
    # Oxigraph (docker-compose.yml)
    f"OXIGRAPH_DATA_PATH={STORE_DIR}",
    f"OXIGRAPH_USER={graph_user}",
    f"OXIGRAPH_PASSWORD={graph_password}",
    f"OXIGRAPH_MEM_LIMIT={MEM_LIMIT}",
    # QLever (docker-compose.qlever.yml)
    f"QLEVER_DATA_PATH={QLEVER_DIR}",
    f"GRAPH_USER={graph_user}",
    f"GRAPH_PASSWORD={graph_password}",
    f"QLEVER_ACCESS_TOKEN={qlever_token}",
    f"QLEVER_MEM_LIMIT={MEM_LIMIT}",
    f"QLEVER_MEMORY={max(2, MEM_GB - 1)}G",
    f"QLEVER_CACHE={max(1, MEM_GB // 4)}G",
    *([f"QLEVER_IMAGE={host.data.qlever_image}"] if host.data.get("qlever_image") else []),
]) + "\n"


# ---- Host basics -----------------------------------------------------------

host_basics(swap_gb=2)

# ---- Data volume -----------------------------------------------------------
# Formatted only if it has no filesystem yet (a new volume), so a re-run, or
# a new server attached to the old volume, keeps the data. Mounted by UUID
# with nofail, so a missing volume doesn't stop the server from booting.

server.shell(
    name=f"Format the data volume if it's new, and mount it at {MOUNT_POINT}",
    commands=[
        f"for i in $(seq 1 30); do [ -e {DEVICE} ] && break; sleep 2; done; "
        f"[ -e {DEVICE} ] || {{ echo 'Data volume {VOLUME_ID} is not attached ({DEVICE} missing).' >&2; exit 1; }}",
        f"blkid {DEVICE} >/dev/null || mkfs.ext4 -q -L oxigraph-data {DEVICE}",
        f"mkdir -p {MOUNT_POINT}",
        f"uuid=$(blkid -s UUID -o value {DEVICE}); "
        f"grep -q \"UUID=$uuid \" /etc/fstab || echo \"UUID=$uuid {MOUNT_POINT} ext4 defaults,nofail 0 2\" >> /etc/fstab",
        f"findmnt -n {MOUNT_POINT} >/dev/null || mount {MOUNT_POINT}",
        # After graph_data_volume_size_gb grows: ext4 grows while mounted,
        # and this does nothing when the filesystem already fills the volume.
        f"resize2fs {DEVICE}",
        f"mkdir -p {STORE_DIR} {QLEVER_DIR}",
    ],
    _sudo=True,
)

# ---- Code and settings -----------------------------------------------------
# The infrastructure repo for the compose files and QLever's scripts, BrainKB
# for Oxigraph's nginx.conf.

check_out([
    (INFRA_URL, INFRA_DIR, local_commit()),
    (BACKEND_URL, BACKEND_DIR, host.data.get("brainkb_branch", "main")),
])

files.put(
    name="Write the graph server's .env",
    src=io.StringIO(graph_env),
    dest=f"{COMPOSE_DIR}/.env",
    mode="600",
)

install_graph_count(ENGINE)
server.shell(
    name="Install brainkb-qlever-export (QLever's store as N-Quads)",
    commands=[f"install -m 755 {COMPOSE_DIR}/qlever/export-nquads.sh /usr/local/bin/brainkb-qlever-export"],
    _sudo=True,
)

# ---- Load a backup, or the other engine's graph ----------------------------
# Only into an empty store: if the engine is running and has records, or its
# directory has files while it isn't running, it stops without changing
# anything, unless replace_graph=true, which moves that data aside first.

if LOAD_BACKUP:
    data_dir, load_file = DATA_DIR[ENGINE], "/var/tmp/graph-load.nq.gz"

    # 1. The graph to load, as gzipped N-Quads in load_file.
    if LOAD_BACKUP == OTHER:
        if OTHER == "oxigraph":
            # Running: its live export. Stopped: a dump of its store directory.
            fetch = (
                f"if docker ps -q -f name=^{OXIGRAPH_CONTAINER}$ | grep -q .; then brainkb-graph-export oxigraph; "
                f"elif [ -n \"$(ls -A {STORE_DIR})\" ]; then "
                f"img=$({COMPOSE['oxigraph']} config --images | grep oxigraph/oxigraph); "
                f"docker run --rm -v {STORE_DIR}:/data $img dump --location /data --format nq; "
                f"else echo 'No Oxigraph store in {STORE_DIR}.' >&2; exit 1; fi"
            )
        else:
            fetch = (
                f"docker ps -q -f name=^{QLEVER_CONTAINER}$ | grep -q . || "
                "{ echo 'QLever is not running, so its graph cannot be exported.' >&2; exit 1; }; "
                "brainkb-graph-export qlever"
            )
        get = f"({fetch}) | gzip -1 > {load_file}; echo \"Exported $(zcat {load_file} | wc -l) records from {OTHER}\""
    else:
        if not DATA_BUCKET:
            raise SystemExit("load_backup from S3 needs the data bucket (enable_data_bucket in tofu).")
        if LOAD_BACKUP == "latest":
            pick = (
                f"name=$(aws s3 ls s3://{DATA_BUCKET}/{BACKUP_PREFIX}/ | awk '{{print $4}}' "
                "| grep -E '^graph-[0-9-]+\\.nq\\.gz$' | sort | tail -1 || true); "
                '[ -n "$name" ] || { echo "No backups found." >&2; exit 1; }'
            )
        else:
            pick = f"name={LOAD_BACKUP}"
        get = (
            f"{pick}; aws s3 cp --only-show-errors s3://{DATA_BUCKET}/{BACKUP_PREFIX}/$name {load_file}; "
            'echo "Downloaded $name"'
        )

    # 2. An empty store to load into.
    aside = (
        f"mv {data_dir} {data_dir}.before-$(date -u +%Y%m%dT%H%M%SZ) && mkdir -p {data_dir} && "
        f"echo 'Moved the previous data aside to {data_dir}.before-*'"
    )
    if REPLACE:
        empty = (
            f"if docker ps -q -f name=^{CONTAINER[ENGINE]}$ | grep -q .; then ({COMPOSE[ENGINE]} stop); fi; "
            f"if [ -n \"$(ls -A {data_dir})\" ]; then {aside}; fi"
        )
    else:
        empty = (
            f"if docker ps -q -f name=^{CONTAINER[ENGINE]}$ | grep -q .; then "
            f"n=$(brainkb-graph-count {ENGINE}); "
            '[ "$n" = 0 ] || { echo "The store already has $n records; not loading (replace_graph=true to load anyway)." >&2; exit 1; }; '
            f"({COMPOSE[ENGINE]} stop); find {data_dir} -mindepth 1 -delete; "
            f"elif [ -n \"$(ls -A {data_dir})\" ]; then "
            f"echo '{data_dir} has files but {ENGINE} is not running; check it by hand, or replace_graph=true.' >&2; exit 1; fi"
        )

    # 3. Load it.
    if ENGINE == "oxigraph":
        load = (
            f"img=$({COMPOSE['oxigraph']} config --images | grep oxigraph/oxigraph); "
            f"zcat {load_file} | docker run --rm -i --memory {MEM_LIMIT} -v {STORE_DIR}:/data $img "
            "load --location /data --format nq --non-atomic"
        )
    else:
        # The same index name start.sh serves (kb); updates start empty on top of it.
        load = (
            f"img=$({COMPOSE['qlever']} config --images | grep qlever); "
            f"zcat {load_file} | docker run --rm -i --memory {MEM_LIMIT} -v {QLEVER_DIR}:/index -w /index "
            f"--entrypoint /qlever/qlever-index $img -i kb -F nq -p false -m {max(1, MEM_GB - 1)}G "
            "2>&1 | tail -3"
        )

    server.shell(
        name=f"Load the graph into {ENGINE} ({LOAD_BACKUP})",
        commands=[
            "export AWS_DEFAULT_REGION=us-east-2; set -eo pipefail; "
            f"trap 'rm -f {load_file}' EXIT; {get}; {empty}; {load}; echo 'Loaded.'"
        ],
        _sudo=True,
    )

# ---- The engine and its nginx ----------------------------------------------
# The other engine stops first: both publish GRAPH_PORT. Its data stays.

server.shell(
    name=f"Stop {OTHER} (if it ran here) and start {ENGINE} and its nginx",
    commands=[
        f"{COMPOSE[OTHER]} down",
        f"{COMPOSE[ENGINE]} up -d --remove-orphans",
    ],
    _sudo=True,
)
server.shell(
    name=f"Check {ENGINE} answers, and nginx asks for the login",
    commands=[
        "for i in $(seq 1 60); do n=$(brainkb-graph-count 2>/dev/null) && break; sleep 5; done; "
        f'[ -n "$n" ] || {{ echo "{ENGINE} is not answering." >&2; exit 1; }}; '
        f'echo "{ENGINE}: $n records"; '
        '[ "$n" -gt 0 ] || echo "The store is empty: load a backup with --data load_backup=latest."',
        # Without the login, nginx should refuse (401): it's up, and protected.
        f"code=$(curl -s -o /dev/null -w %{{http_code}} http://localhost:{GRAPH_PORT}/query); "
        '[ "$code" = 401 ] || { echo "nginx answered $code without a login (expected 401)." >&2; exit 1; }',
    ],
    _sudo=True,
)

# ---- Nightly backup --------------------------------------------------------

if DATA_BUCKET:
    install_backup(DATA_BUCKET)

# ---- Metrics for the monitoring server -------------------------------------
# Only with a monitoring server (enable_monitoring_server in tofu): host and container metrics, and the
# graph's record count and backup age.

if host.data.get("monitoring"):
    install_monitoring_agent()
    install_graph_metrics()
