#!/usr/bin/env bash
# QLever on the sandbox's graph server (graph_engine = "qlever" in tofu). Mounted into the official
# QLever image by docker-compose.qlever.yml.
#
# The first time (no index in /index yet) it builds an empty index, which QLever needs to start;
# pyinfra/graph.py builds it from a backup instead when asked (--data load_backup=...). After that,
# the backend's SPARQL updates are kept as QLever's update delta (--persist-updates), and QLever
# merges the delta into the index by itself once it grows (--rebuild-index-strategy automatic).
set -euo pipefail
NAME="${QLEVER_INDEX_NAME:-kb}"
cd /index

if [ ! -f "$NAME.meta-data.json" ]; then
  echo "[start] No index yet: creating an empty index '$NAME'"
  : > /tmp/empty.nt
  /qlever/qlever-index -i "$NAME" -f /tmp/empty.nt -F nt -p false 2>&1 | tail -1
fi

# Queries killed mid-sort leave external-sort files behind; nothing uses them before the server starts.
rm -f ./"$NAME".sort.*
ulimit -Sn "$(ulimit -Hn)" 2>/dev/null || true

exec /qlever/qlever-server -i "$NAME" -p 7001 \
  -j "${QLEVER_THREADS:-2}" -m "${QLEVER_MEMORY:-8G}" -c "${QLEVER_CACHE:-2G}" \
  -s "${QLEVER_TIMEOUT:-120s}" \
  -a "${QLEVER_ACCESS_TOKEN:?QLEVER_ACCESS_TOKEN must be set}" \
  --persist-updates \
  --rebuild-index-strategy "${QLEVER_REBUILD_STRATEGY:-automatic:10000:1000000:0.1}" \
  --set-runtime-parameter "request-body-limit=0 B"
