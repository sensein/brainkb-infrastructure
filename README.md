# brainkb-infrastructure

Deployment configuration for BrainKB: OpenTofu for the AWS resources, PyInfra
for setting up the server, and the compose files and env templates the apps
run with.

## The apps

BrainKB is two application repos, deployed together:

- [`sensein/brainkb-ui`](https://github.com/sensein/brainkb-ui): Next.js frontend
- [`sensein/BrainKB`](https://github.com/sensein/BrainKB): Python backend (API token
  manager, query service, ML service, user management service, Oxigraph SPARQL store)

The backend runs in Docker, from the compose files here. The UI runs on the
server under PM2, with brainkb-ui's `bin/up-node.sh`; this repo holds its env
template (`ui.env.template`) but doesn't build or run it (see `decisions.md`
§12).

## How the pieces fit

Two tools, two jobs:

- **OpenTofu** (`tofu/`) builds the AWS side: the server, its disk,
  security groups, the load balancer, HTTPS certificate, DNS names, and
  the FSx for Lustre drive with its S3 bucket. Each change is a plan you
  read and then apply.
- **PyInfra** (`pyinfra/`) sets up what runs on that server: swap,
  Docker, Node/PM2, the three repo checkouts, both env files, the backend
  stack, the UI, and the FSx mount. One command, safe to re-run; it reads
  the server it targets from `tofu output`.

Secrets (passwords, OAuth client secrets, session keys) are never in this
repo. For the sandbox they also aren't in files on anyone's laptop: they
live in **AWS SSM Parameter Store** under `/brainkb/sandbox/`, and PyInfra
fills them into the env templates at deploy time.
`pyinfra/push-secrets.py` stores or updates one.

## Where things stand

For now OpenTofu and PyInfra manage only the sandbox.

| | Sandbox |
|---|---|
| Address | test.brainkb.org for now (and `usermanagement.`, `mlservice.`, `queryservice.` under it) |
| Server built by | OpenTofu (`tofu/environments/sandbox/`) |
| Set up by | PyInfra (`pyinfra/`) |
| Oxigraph version | Pinned in `sandbox/docker-compose.yml` (the `OXIGRAPH_VERSION` default) |
| Oxigraph data | Server's disk (`/home/ubuntu/oxigraph-db`); nightly backups to FSx at `/fsx/backups`, copied to the S3 bucket |
| Secrets | SSM Parameter Store, `/brainkb/sandbox/` |

The older sandbox at sandbox.brainkb.org runs on a different, older
server, and is currently set up by hand from `sandbox/`. Its data was
copied to test.brainkb.org with `pyinfra/copy-old-graph.sh`; it's kept
running for now.

Production: not completed yet.

Not yet automated: OAuth callback URLs at GitHub/ORCID/Globus, MCP, Ollama,
and backups and graph history beyond the sandbox's nightly export (rules to
be settled in #24).

## Standing up or updating the sandbox

These steps need the `sensein-sso` AWS profile and a login with it; see
[One-time setup on your laptop](pyinfra/README.md#one-time-setup-on-your-laptop)
in `pyinfra/README.md`. Both steps run on your laptop, in your local clone
of this repo (brainkb-infrastructure); neither needs a login on the server.

1. **AWS resources (OpenTofu)**: the server, load balancer, DNS names,
   FSx and its S3 bucket. Only needed when these change. In
   `tofu/environments/sandbox/`: `tofu plan -var-file=sandbox.tfvars`,
   read the plan, then `tofu apply -var-file=sandbox.tfvars` (see its
   README).
2. **What runs on the server (PyInfra)**: code, settings, the backend
   stack, the UI, the FSx mount and backups. This is the usual deploy.
   From the repo's top folder:
   `pyinfra pyinfra/inventory.py pyinfra/deploy.py` (add
   `--data build_ui=false` to skip the ten-minute UI build). It connects
   to the server over SSM (see `pyinfra/README.md`).

Day to day, only step 2 is needed. The server runs this repo at the same
commit as your local clone, so `git pull` first; the deploy stops if your
changes aren't committed and pushed, and asks before deploying a local
clone that's behind GitHub.

## Layout

```
brainkb-infrastructure/
├── README.md
├── decisions.md              # why things are set up the way they are
├── discovery.md              # inventory of the hand-built production AWS resources
├── bootstrap.md              # one-time, non-automatable host/AWS setup
├── bootstrap/state/          # OpenTofu: the S3 bucket + lock table that hold tofu's state
├── tofu/
│   ├── modules/brainkb/      # server, SGs, IAM, ALB, cert, DNS, FSx + S3
│   └── environments/
│       ├── sandbox/          # test.brainkb.org, built with the module
│       └── production/       # adopts the existing production resources
├── pyinfra/                  # server setup for the tofu sandbox
│   ├── inventory.py          # finds the server from `tofu output`
│   ├── deploy.py             # the setup steps
│   ├── ssh-via-ssm.sh        # SSH without an open port 22
│   ├── push-secrets.py       # store secrets in SSM Parameter Store
│   ├── copy-old-graph.sh     # one-time copy of the old sandbox's data
│   └── README.md
├── production/
│   ├── docker-compose.yml    # backend only; the UI runs under PM2 (see "The apps")
│   ├── backend.env.template
│   ├── ui.env.template       # becomes brainkb-ui's .env.local; PM2 deploy, not Docker
│   └── README.md
├── sandbox/
│   ├── docker-compose.yml    # same shape, sandbox-scoped names/network/ports
│   ├── backend.env.template
│   ├── ui.env.template
│   ├── new-server-setup.md   # the manual version of what PyInfra does
│   └── README.md
└── .github/workflows/
    ├── tofu.yml              # fmt + validate on every PR that touches tofu/
    ├── sandbox-deploy.yml    # not in use: needs a self-hosted runner; deploy with PyInfra
    └── production-deploy.yml # not in use: needs a self-hosted runner
```

## Expected checkout layout

The backend compose file assumes `BrainKB` is checked out as a sibling of this repo:

```
some-parent-dir/
├── brainkb-infrastructure/
├── brainkb-ui/       # cloned/pulled directly on the deploy host, run via PM2 in place
└── BrainKB/
```

Override `BACKEND_REPO_PATH` in the environment (or in each `.env`) if your layout differs —
see `production/README.md` and `sandbox/README.md` for details.

## More

See each environment's README, `pyinfra/README.md`, and `bootstrap.md` for
details, and `decisions.md` for the reasoning.
