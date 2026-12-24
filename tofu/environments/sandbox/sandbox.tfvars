# sandbox.brainkb.org (2026-12-17): the same setup as test (tofu/environments/test) as of infra #29, #31
# and #32. Committed to git: no secrets or personal operator IPs.

region = "us-east-2"

# The default VPC in the account, per discovery.md.
vpc_id = "vpc-056bce0f8a2a73bfe"

# All three default-VPC subnets (one per AZ). The servers land in subnet_ids[0] (us-east-2a); the ALB
# spans all three.
subnet_ids = [
  "subnet-04b630da6d9b3674c", # us-east-2a
  "subnet-0d82ab2916c10c979", # us-east-2b
  "subnet-01126225d35c86c11", # us-east-2c
]

# The app server: 8 GB, as on test. Changing the type is in place (a few minutes down, same disk).
instance_type = "t3.large"

# Reuses the existing EC2 key pair in the account (access is SSM; the name is a leftover).
ssh_key_name = "rabbit-mq-server"

# Route 53 hosted zone for brainkb.org, per discovery.md.
hosted_zone_id = "Z06918342ADZVPCW09HXW"

# ssh_allowed_cidrs intentionally not set here: do it locally, via sandbox.auto.tfvars (gitignored) or
# TF_VAR_ssh_allowed_cidrs.

# Same services and ports as test. Keep queryservice last: listener-rule priorities follow list order.
alb_targets = [
  {
    name              = "ui"
    hostname          = "sandbox.brainkb.org"
    port              = 3000
    health_check_path = "/"
  },
  {
    name              = "usermgmt"
    hostname          = "usermanagement.sandbox.brainkb.org"
    port              = 8004
    health_check_path = "/"
  },
  {
    name              = "queryservice"
    hostname          = "queryservice.sandbox.brainkb.org"
    port              = 8010
    health_check_path = "/"
  },
]

create_app_dns_records = true

# True (2026-12-17): the sandbox.* names were the old hand-built sandbox's (A aliases to sandbox-alb, with
# their certificate validation records). This stack takes them over; the old sandbox is retired.
# mlservice.sandbox.brainkb.org stays with the old setup until it's cleaned up (no ML service here).
dns_allow_overwrite = true

# No FSx; nightly graph backups go straight to this stack's own S3 bucket.
enable_fsx         = false
enable_data_bucket = true

# The graph database on a server of its own, on its own EBS volume that tofu won't delete
# (prevent_destroy). 16 GB on Graviton, as on test. It runs QLever behind the BrainKB Storage API
# (port 8080) with PostgreSQL next to it (port 5432); both ports are open to the app server only.
# The servers' instance names (labels only): brainkb-sandbox-app, -graph, -monitoring.
instance_name_prefix = "brainkb-sandbox"

enable_graph_server       = true
graph_instance_type       = "r8g.large"
graph_data_volume_size_gb = 100
graph_port                = 8080
graph_postgres_port       = 5432

# Its own monitoring server, as on test: status page and Grafana at status.sandbox.brainkb.org.
enable_monitoring_server = true
monitoring_hostname      = "status.sandbox.brainkb.org"
monitoring_instance_type = "t4g.small"

# BrainKB's MCP server on the app server: https://mcp.sandbox.brainkb.org/mcp (took over the old
# sandbox's name). Branch: --data mcp_branch=... (default main).
enable_mcp   = true
mcp_hostname = "mcp.sandbox.brainkb.org"

sso_extra_return_urls = []
