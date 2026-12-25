"""PyInfra inventory for the OpenTofu-managed environments.

BRAINKB_ENV picks the environment, and is required so a deploy never goes to
the wrong one by default:

    BRAINKB_ENV=sandbox   sandbox.brainkb.org (tofu/environments/sandbox)
    BRAINKB_ENV=test      test.brainkb.org    (tofu/environments/test)

The hosts come from `tofu output` in that environment's directory, so this
always targets whatever instances tofu currently manages. Run pyinfra from
anywhere inside the repo, with AWS credentials for the account and tofu
initialised in that directory.

PyInfra treats every module-level list in this file as a host group, so
everything except `sandbox` (the app server, in either environment), `graph`
(the graph server) and `monitoring` (the monitoring server) is prefixed with
an underscore.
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

# Each environment: its tofu directory and its secrets in SSM. test keeps "sandbox" in its SSM path, as in
# its AWS names (renaming them would replace the resources); the sandbox's are "sandbox2".
_ENVIRONMENTS = {
    "sandbox": {"tofu_dir": "sandbox", "ssm_prefix": "/brainkb/sandbox2"},
    "test": {"tofu_dir": "test", "ssm_prefix": "/brainkb/sandbox"},
}
_env_name = os.environ.get("BRAINKB_ENV", "")
if _env_name not in _ENVIRONMENTS:
    raise SystemExit(
        f"Set BRAINKB_ENV to the environment to deploy: {' or '.join(_ENVIRONMENTS)} "
        f"(got {_env_name!r}). For example: BRAINKB_ENV=sandbox pyinfra pyinfra/inventory.py ..."
    )
_env = _ENVIRONMENTS[_env_name]

_outputs = json.loads(
    subprocess.run(
        ["tofu", "output", "-json"],
        cwd=_REPO_ROOT / "tofu" / "environments" / _env["tofu_dir"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
)
_instance_id = _outputs["instance_id"]["value"]
_public_hostname = _outputs["app_hostnames"]["value"][0]  # sandbox.brainkb.org or test.brainkb.org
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
            "brainkb_env": _env_name,
            "ssm_prefix": _env["ssm_prefix"],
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
            "brainkb_env": _env_name,
            "ssm_prefix": _env["ssm_prefix"],
            "data_bucket_name": _data_bucket_name,
            "data_volume_id": _graph["data_volume_id"],
            "graph_port": _graph["port"],
            # PostgreSQL on the graph server: with it, deploy.py runs qlever.py there.
            "graph_postgres_port": _graph.get("postgres_port"),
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
            "brainkb_env": _env_name,
            "ssm_prefix": _env["ssm_prefix"],
            "monitoring": _monitoring,
            "app_hostname": _public_hostname,
            "app_private_ip": _app_private_ip,
            "graph": _graph,
            "mcp": _outputs["pyinfra"]["value"].get("mcp"),
        },
    )
] if _monitoring else []
