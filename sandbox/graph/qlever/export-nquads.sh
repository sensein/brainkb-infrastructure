#!/usr/bin/env bash
# Writes the whole QLever store to stdout as N-Quads, the format the nightly
# backup keeps (brainkb-graph-backup) and any RDF store can load.
# Installed on the graph server as brainkb-graph-export by pyinfra/qlever.py.
#
# QLever's tab-separated results don't escape literals as N-Triples does, so
# each graph is exported with CONSTRUCT as N-Triples, and its IRI is appended
# to every line. Triples outside the named graphs are in QLever's built-in
# default graph and are written as plain triples.
#
#   brainkb-graph-export [env-file]    (default: the Storage stack's .env)
set -euo pipefail
ENV_FILE="${1:-/home/ubuntu/sandbox-workspace/qlever_database/.env}"
TOKEN="${QLEVER_ACCESS_TOKEN:-$(grep -E '^QLEVER_ACCESS_TOKEN=' "$ENV_FILE" | cut -d= -f2-)}"
# QLever's own port, which listens on this server only.
URL="${QLEVER_URL:-http://127.0.0.1:7001/}"
DEFAULT_GRAPH="http://qlever.cs.uni-freiburg.de/builtin-functions/default-graph"

# $1: Accept, $2: query. The access token allows a timeout longer than the server's default.
query() {
  curl -sSf -X POST "$URL" -H "Authorization: Bearer $TOKEN" -H "Accept: $1" \
    --data-urlencode "query=$2" --data-urlencode "timeout=86400s" < /dev/null
}

graphs=$(query text/tab-separated-values 'SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }' \
  | tail -n +2 | sed -E 's/^<(.*)>$/\1/')

query application/n-triples "CONSTRUCT { ?s ?p ?o } WHERE { GRAPH <$DEFAULT_GRAPH> { ?s ?p ?o } }" \
  | sed '/^$/d'
while IFS= read -r g; do
  [ -n "$g" ] && [ "$g" != "$DEFAULT_GRAPH" ] || continue
  # Each line ends with " ."; the graph goes in front of it (awk, so no character in the IRI is special).
  query application/n-triples "CONSTRUCT { ?s ?p ?o } WHERE { GRAPH <$g> { ?s ?p ?o } }" \
    | awk -v g="$g" 'NF { print substr($0, 1, length($0) - 2) " <" g "> ." }'
done <<< "$graphs"
