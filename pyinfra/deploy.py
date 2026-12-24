"""Deploy the sandbox: app.py on the app server, graph.py on the graph server, monitoring.py on the
monitoring server. On the sandbox the graph server runs the QLever stack (qlever.py instead of graph.py).

    pyinfra pyinfra/inventory.py pyinfra/deploy.py                   # both servers
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit sandbox   # app server only
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit graph     # graph server only
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit monitoring   # monitoring server only
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --data brainkb_branch=my-branch
    pyinfra pyinfra/inventory.py pyinfra/deploy.py --data build_ui=false

The graph server exists only with enable_graph_server in tofu, the monitoring
server only with enable_monitoring_server. See pyinfra/README.md.
"""

from pathlib import Path

from pyinfra import host, local

HERE = Path(host.data.repo_root) / "pyinfra"
if "graph" in host.groups:
    # With PostgreSQL on the graph server (graph_postgres_port in tofu) it runs the QLever stack;
    # otherwise Oxigraph.
    local.include(str(HERE / ("qlever.py" if host.data.get("graph_postgres_port") else "graph.py")))
elif "monitoring" in host.groups:
    local.include(str(HERE / "monitoring.py"))
else:
    local.include(str(HERE / "app.py"))
