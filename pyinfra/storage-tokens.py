#!/usr/bin/env python3
"""Create query_service's three Storage API tokens and store them in SSM.

Run once after the graph server's first deploy (pyinfra/qlever.py), and again
to replace the tokens. Then deploy the app server, which reads them.

    BRAINKB_ENV=sandbox pyinfra/storage-tokens.py

What it does:
1. Reads ADMIN_PASSWORD from the graph secrets in SSM.
2. On the graph server (over SSH through SSM), asks the Storage API for three
   tokens. The password goes in through standard input, not the command line.
3. Stores each token as its own parameter in the backend secrets. No other
   parameter is read, changed or removed.

    STORAGE_API_TOKEN           read, write, admin   query_service's own work, queries by admins
    STORAGE_API_USER_TOKEN      read                 queries by other users
    STORAGE_API_ANALYST_TOKEN   read, analyst        federated queries by analysts

The tokens do not expire. Old tokens keep working until they are revoked in
the Storage API (DELETE /auth/tokens/{id}); the token ids are printed.
Only names and ids are printed, never a token.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGION = os.environ.get("AWS_REGION", "us-east-2")
SSM_PREFIXES = {"sandbox": "/brainkb/sandbox2", "test": "/brainkb/sandbox"}  # as in inventory.py
TOKENS = {
    "STORAGE_API_TOKEN": ["read", "write", "admin"],
    "STORAGE_API_USER_TOKEN": ["read"],
    "STORAGE_API_ANALYST_TOKEN": ["read", "analyst"],
}


def run(command, stdin=None):
    result = subprocess.run(command, input=stdin, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"{' '.join(command[:3])} failed (exit {result.returncode}):\n{result.stderr.strip()}")
    return result.stdout


def token_request(password, key, scopes, username="admin"):
    return json.dumps({"username": username, "password": password, "name": f"query_service {key}", "scopes": scopes})


def parse_token(key, answer):
    try:
        body = json.loads(answer)
        return body["token"], body["id"]
    except (ValueError, KeyError):
        # The Storage API's own message (wrong password, a scope the admin lacks); it holds no secret.
        sys.exit(f"The Storage API did not issue {key}: {answer.strip()[:300]}")


def main():
    env = os.environ.get("BRAINKB_ENV", "")
    if env not in SSM_PREFIXES:
        sys.exit(f"Set BRAINKB_ENV to {' or '.join(SSM_PREFIXES)}.")
    prefix = SSM_PREFIXES[env]

    outputs = json.loads(subprocess.run(
        ["tofu", "output", "-json"], cwd=HERE.parent / "tofu" / "environments" / env,
        check=True, capture_output=True, text=True).stdout)
    graph = outputs["pyinfra"]["value"].get("graph")
    if not graph or not graph.get("postgres_port"):
        sys.exit(f"{env} has no graph server with the QLever stack (graph_postgres_port in tofu).")

    password = run([
        "aws", "ssm", "get-parameter", "--region", REGION, "--with-decryption",
        "--name", f"{prefix}/graph/ADMIN_PASSWORD", "--query", "Parameter.Value", "--output", "text",
    ]).strip()

    key_file = os.path.expanduser(os.environ.get("BRAINKB_SSH_KEY", "~/.ssh/id_ed25519"))
    os.environ["BRAINKB_SSH_KEY"] = key_file
    ssh = [
        "ssh", "-i", key_file, "-o", f"ProxyCommand={HERE / 'ssh-via-ssm.sh'} %h %p",
        "-o", "StrictHostKeyChecking=accept-new", f"ubuntu@{graph['instance_id']}",
        f"curl -sS -H 'Content-Type: application/json' --data-binary @- http://localhost:{graph['port']}/auth/tokens",
    ]

    # push-secrets.py's put(): the value goes to SSM through a private file, not a command line.
    spec = importlib.util.spec_from_file_location("push_secrets", HERE / "push-secrets.py")
    push_secrets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(push_secrets)

    for key, scopes in TOKENS.items():
        token, token_id = parse_token(key, run(ssh, stdin=token_request(password, key, scopes)))
        push_secrets.put(prefix, "backend", key, token)
        print(f"Stored {prefix}/backend/{key} (token id {token_id}, scopes: {', '.join(scopes)})")
    print("Next: deploy the app server (pyinfra pyinfra/inventory.py pyinfra/deploy.py --limit sandbox).")


if __name__ == "__main__":
    main()
