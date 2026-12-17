"""PyInfra inventory for the OpenTofu-managed sandbox.

The host comes from `tofu output` in tofu/environments/sandbox, so this
always targets whatever instance tofu currently manages. Run pyinfra from
anywhere inside the repo, with AWS credentials for the account and tofu
initialised in that directory.

PyInfra treats every module-level list in this file as a host group, so
everything except `sandbox` (the app server), `graph` (the graph server) and
`monitoring` (the monitoring server) is prefixed with an underscore.
"""

import json
import os
import subprocess
from pathlib import Path

_REPO_ROOT = Path(
    subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
)
_HERE = _REPO_ROOT / "pyinfra"

_outputs = json.loads(
    subprocess.run(
        ["tofu", "output", "-json"],
        cwd=_REPO_ROOT / "tofu" / "environments" / "sandbox",
        check=True,
        capture_output=True,
        text=True,
    ).stdout
)
_instance_id = _outputs["instance_id"]["value"]
_public_hostname = _outputs["app_hostnames"]["value"][0]  # test.brainkb.org
# Both null when the sandbox runs without FSx (enable_fsx = false).
_fsx_dns_name = _outputs["pyinfra"]["value"]["fsx_dns_name"]
_fsx_mount_name = _outputs["pyinfra"]["value"]["fsx_mount_name"]
# The S3 bucket for nightly graph backups; null when it isn't enabled.
_data_bucket_name = _outputs["pyinfra"]["value"].get("data_bucket_name")
# The graph server (enable_graph_server); null when Oxigraph runs on the
# app server.
_graph = _outputs["pyinfra"]["value"].get("graph")
# The monitoring server (enable_monitoring_server); null when there isn't one.
_monitoring = _outputs["pyinfra"]["value"].get("monitoring")
_app_private_ip = _outputs["pyinfra"]["value"].get("app_private_ip")

_ssh_key = os.path.expanduser(os.environ.get("BRAINKB_SSH_KEY", "~/.ssh/id_ed25519"))
# The ProxyCommand script inherits this to find the matching .pub.
os.environ["BRAINKB_SSH_KEY"] = _ssh_key

# Generated, not committed: it embeds this checkout's absolute paths.
_ssh_config = _HERE / ".ssh_config"
_ssh_config.write_text("".join(
    f"Host {instance_id}\n"
    f"  User ubuntu\n"
    f"  IdentityFile {_ssh_key}\n"
    f"  ProxyCommand {_HERE / 'ssh-via-ssm.sh'} %h %p\n"
    for instance_id in [_instance_id] + ([_graph["instance_id"]] if _graph else [])
    + ([_monitoring["instance_id"]] if _monitoring else [])
))

sandbox = [
    (
        _instance_id,
        {
            "ssh_user": "ubuntu",
            "ssh_key": _ssh_key,
            "ssh_config_file": str(_ssh_config),
            "repo_root": str(_REPO_ROOT),
            "public_hostname": _public_hostname,
            "fsx_dns_name": _fsx_dns_name,
            "fsx_mount_name": _fsx_mount_name,
            "data_bucket_name": _data_bucket_name,
            "graph": _graph,
            "monitoring": _monitoring,
            # The MCP server on this server (enable_mcp), or None.
            "mcp": _outputs["pyinfra"]["value"].get("mcp"),
            # Sign-in callbacks of monitoring servers outside this stack (status.brainkb.org).
            "sso_extra_return_urls": _outputs["pyinfra"]["value"].get("sso_extra_return_urls") or [],
        },
    )
]

# Empty when there's no graph server.
graph = [
    (
        _graph["instance_id"],
        {
            "ssh_user": "ubuntu",
            "ssh_key": _ssh_key,
            "ssh_config_file": str(_ssh_config),
            "repo_root": str(_REPO_ROOT),
            "data_bucket_name": _data_bucket_name,
            "data_volume_id": _graph["data_volume_id"],
            "graph_port": _graph["port"],
            # tofu's graph_engine: "oxigraph" or "qlever" (older outputs: Oxigraph).
            "graph_engine": _graph.get("engine") or "oxigraph",
            "monitoring": _monitoring,
        },
    )
] if _graph else []

# Empty when there's no monitoring server.
monitoring = [
    (
        _monitoring["instance_id"],
        {
            "ssh_user": "ubuntu",
            "ssh_key": _ssh_key,
            "ssh_config_file": str(_ssh_config),
            "repo_root": str(_REPO_ROOT),
            "monitoring": _monitoring,
            "app_hostname": _public_hostname,
            "app_private_ip": _app_private_ip,
            "graph": _graph,
            "mcp": _outputs["pyinfra"]["value"].get("mcp"),
        },
    )
] if _monitoring else []
