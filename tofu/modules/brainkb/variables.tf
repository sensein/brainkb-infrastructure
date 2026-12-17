variable "environment" {
  description = "Environment name (e.g., \"sandbox\", \"production\"). Used in resource names and tags."
  type        = string
}

variable "vpc_id" {
  description = "ID of an existing VPC to place resources in. v1 reuses the account's default VPC (see discovery.md); a dedicated VPC is a v2 direction."
  type        = string
}

variable "subnet_ids" {
  description = "Existing subnet IDs. Must cover at least two AZs — the ALB spans them all for multi-AZ resilience. The EC2 lands in subnet_ids[0]."
  type        = list(string)

  validation {
    condition     = length(var.subnet_ids) >= 2
    error_message = "At least two subnets are required (ALB is multi-AZ)."
  }
}

variable "instance_type" {
  description = "EC2 instance type for the BrainKB host."
  type        = string
  default     = "t3.medium"
}

variable "ami_id" {
  description = "Explicit AMI ID. If null, the module looks up the latest Ubuntu 22.04 LTS (Canonical, hvm-ssd-gp3, amd64)."
  type        = string
  default     = null
}

variable "ssh_key_name" {
  description = "Name of an existing EC2 key pair used for SSH access. Confirmed present in the account per discovery.md (e.g., \"rabbit-mq-server\")."
  type        = string
}

variable "ssh_allowed_cidrs" {
  description = "CIDR blocks allowed inbound to port 22. Empty by default — SSM Session Manager is the recommended access path (decisions.md §5). Do NOT set to 0.0.0.0/0."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.ssh_allowed_cidrs, "0.0.0.0/0")
    error_message = "0.0.0.0/0 is not an allowed value for ssh_allowed_cidrs. Use SSM Session Manager, a bastion, or a specific operator IP."
  }
}

variable "ssh_user" {
  description = "OS user for SSH login. Ubuntu AMIs default to \"ubuntu\"."
  type        = string
  default     = "ubuntu"
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone ID for brainkb.org. Used by dns.tf for the ACM validation CNAMEs and per-hostname A-ALIAS records."
  type        = string
}

variable "ui_port" {
  description = "Port the Next.js UI listens on."
  type        = number
  default     = 3000
}

variable "backend_port" {
  description = "Port the primary backend service listens on."
  type        = number
  default     = 8000
}

variable "root_volume_size_gb" {
  description = "Size of the EC2 root EBS volume in GB."
  type        = number
  default     = 30
}

variable "alb_targets" {
  description = "ALB routing targets. Each entry creates a target group + HTTPS listener rule that forwards its hostname to the given port on the EC2 host. At least one entry is required."
  type = list(object({
    name              = string
    hostname          = string
    port              = number
    health_check_path = optional(string, "/")
  }))

  validation {
    condition     = length(var.alb_targets) >= 1
    error_message = "At least one alb_targets entry is required."
  }
}

variable "acm_certificate_arn" {
  description = "ARN of an existing ACM certificate covering all alb_targets hostnames. If null (default), the module creates one and DNS-validates it via Route 53."
  type        = string
  default     = null
}

variable "create_app_dns_records" {
  description = "If true, create an A-ALIAS record per alb_targets hostname pointing at the ALB. Set false to build the stack without moving any hostname onto it; the ACM cert and its validation records are created either way."
  type        = bool
  default     = true
}

variable "dns_allow_overwrite" {
  description = "If true, Route 53 records may replace existing records with the same name+type. Appropriate for sandbox where records already exist from the manual setup (see sandbox/notes.md); never set true for production — import existing records into state before apply instead."
  type        = bool
  default     = false
}

variable "enable_fsx" {
  description = "If true, provision FSx for Lustre + a linked S3 data-repo bucket. Sandbox defaults to false (Oxigraph uses a Docker named volume per bootstrap.md); production sets true."
  type        = bool
  default     = false
}

variable "enable_data_bucket" {
  description = "If true, create the S3 data bucket (nightly graph backups go there) even without FSx. The bucket is also created whenever enable_fsx is true."
  type        = bool
  default     = false
}

variable "backup_retention_days" {
  description = "Days the nightly graph backups (objects under backups/ in the data bucket) are kept before S3 deletes them."
  type        = number
  default     = 30

  validation {
    condition     = var.backup_retention_days >= 1
    error_message = "backup_retention_days must be at least 1."
  }
}

variable "fsx_storage_capacity_gb" {
  description = "FSx for Lustre storage capacity in GB. AWS minimums: SCRATCH_2 and PERSISTENT_2 both start at 1200."
  type        = number
  default     = 1200
}

variable "fsx_deployment_type" {
  description = "FSx for Lustre deployment type. PERSISTENT_2 is required for the S3 data repository association in storage.tf; SCRATCH_2 has no replication and doesn't support it."
  type        = string
  default     = "SCRATCH_2"

  validation {
    condition     = contains(["SCRATCH_2", "PERSISTENT_1", "PERSISTENT_2"], var.fsx_deployment_type)
    error_message = "fsx_deployment_type must be SCRATCH_2, PERSISTENT_1, or PERSISTENT_2."
  }
}

variable "fsx_throughput_per_unit_storage" {
  description = "Throughput in MB/s per TiB. Applies to PERSISTENT_* only; ignored for SCRATCH_2. Minimum 125 for PERSISTENT_2."
  type        = number
  default     = 125
}

variable "fsx_data_compression" {
  description = "FSx data compression type. NONE or LZ4."
  type        = string
  default     = "LZ4"

  validation {
    condition     = contains(["NONE", "LZ4"], var.fsx_data_compression)
    error_message = "fsx_data_compression must be NONE or LZ4."
  }
}

variable "fsx_s3_import_events" {
  description = "S3 events that trigger FSx import (S3 → FSx). The default omits DELETED, so deleting an object in S3 does not delete the file on FSx."
  type        = list(string)
  default     = ["NEW", "CHANGED"]
}

variable "fsx_s3_export_events" {
  description = "FSx events that trigger S3 export (FSx → S3). The default omits DELETED, so deleting a file on FSx does not delete it in S3. It does not protect against a bad SPARQL DELETE or migration, which changes files; bucket versioning keeps the earlier versions."
  type        = list(string)
  default     = ["NEW", "CHANGED"]
}

variable "data_bucket_noncurrent_version_days" {
  description = "Days S3 keeps an old (noncurrent) version of an object in the data bucket before deleting it. This is the window for recovering from a bad write."
  type        = number
  default     = 30

  validation {
    condition     = var.data_bucket_noncurrent_version_days >= 1
    error_message = "data_bucket_noncurrent_version_days must be at least 1."
  }
}

variable "data_bucket_name" {
  description = "Explicit S3 data-bucket name. If null, defaults to \"sensein-<local.name>-data\". Must be globally unique across S3."
  type        = string
  default     = null
}

variable "enable_graph_server" {
  description = "If true, run the graph database (Oxigraph or QLever, see graph_engine, and its nginx) on a server of its own (graph.tf), reachable only from the app server. The nightly backups then come from that server."
  type        = bool
  default     = false
}

variable "sso_extra_return_urls" {
  description = "Sign-in callbacks of monitoring servers outside this stack that sign in through this environment's user-management (e.g. https://status.brainkb.org/manage/sso/callback). pyinfra adds them to USERMANAGEMENT_CLI_RETURN_URLS, with the audience monitoring."
  type        = list(string)
  default     = []
}

variable "enable_mcp" {
  description = "If true, run BrainKB's MCP server (sensein/brainkb_mcp) on the app server, at mcp_hostname on this ALB with a certificate of its own (mcp.tf). pyinfra/app.py deploys it."
  type        = bool
  default     = false
}

variable "mcp_hostname" {
  description = "Public hostname of the MCP server (its endpoint is https://<hostname>/mcp)."
  type        = string
  default     = null
}

variable "mcp_port" {
  description = "Port of the MCP server on the app server (the ALB forwards to it)."
  type        = number
  default     = 8080
}

variable "mcp_metrics_port" {
  description = "Port of the MCP server's Prometheus metrics on the app server, open to the monitoring server only."
  type        = number
  default     = 9101
}

variable "mcp_url" {
  description = "Base URL of a BrainKB MCP server deployed outside this stack, for the monitoring server to check (GET <url>/healthz). Null: the one this stack runs (enable_mcp), if any."
  type        = string
  default     = null
}

variable "qlever_instance_id" {
  description = "A QLever server outside this stack (sensein/qlever_database, its own CloudFormation stack) for the monitoring server to watch: its API health on port 80 (public), and its metrics on 9100-9102, which tofu opens on that server's security group to the monitoring server's Elastic IP alone. Null: not watched."
  type        = string
  default     = null
}

variable "graph_engine" {
  description = "The graph database on the graph server: \"oxigraph\" or \"qlever\". Both answer the backend the same way (an nginx with the same login and Oxigraph's /query, /update and /store), so the backend needs no change. Each keeps its own data on the graph volume, so switching back finds the other's data as it was. Changing it changes nothing in AWS; the next pyinfra deploy of the graph server switches (pyinfra/README.md, \"Graph server\")."
  type        = string
  default     = "oxigraph"

  validation {
    condition     = contains(["oxigraph", "qlever"], var.graph_engine)
    error_message = "graph_engine must be \"oxigraph\" or \"qlever\"."
  }
}

variable "graph_instance_type" {
  description = "EC2 instance type for the graph server."
  type        = string
  default     = "t3.medium"
}

variable "graph_ami_id" {
  description = "Image for the graph server. Null: the latest Ubuntu 22.04 for the instance type's architecture (Graviton types get arm64). Changing it on a running server does nothing (ignore_changes)."
  type        = string
  default     = null
}

variable "graph_root_volume_size_gb" {
  description = "Root EBS volume of the graph server in GB (OS and Docker images; the graph has its own volume)."
  type        = number
  default     = 30
}

variable "graph_data_volume_size_gb" {
  description = "EBS volume for the graph store in GB. Growing it is an in-place change (AWS allows one change per volume every 6 hours, and no shrinking); the next deploy grows the filesystem."
  type        = number
  default     = 30
}

variable "graph_instance_name" {
  description = "Name tag of the graph server's EC2 instance; null: <name>-graph, like its other resources."
  type        = string
  default     = null
}

variable "graph_allowed_cidrs" {
  description = "Outside addresses (CIDRs) allowed to the graph database's port, behind its login; for testing. Empty: the app server only."
  type        = list(string)
  default     = []
}

variable "graph_port" {
  description = "Port of the graph database's nginx on the graph server, open to the app server only."
  type        = number
  default     = 7878
}

variable "enable_monitoring_server" {
  description = "If true, run monitoring (Prometheus and Grafana, monitoring.tf) on a small server of its own, with a public status page at monitoring_hostname through this ALB."
  type        = bool
  default     = false
}

variable "monitoring_hostname" {
  description = "Hostname of the status page and Grafana, e.g. status.test.brainkb.org. It gets its own certificate on the ALB listener."
  type        = string
  default     = null
}

variable "monitoring_instance_type" {
  description = "EC2 instance type for the monitoring server. Graviton types get the arm64 image."
  type        = string
  default     = "t4g.small"
}

variable "monitoring_ami_id" {
  description = "Image for the monitoring server. Null: the latest Ubuntu 22.04 for the instance type's architecture."
  type        = string
  default     = null
}

variable "monitoring_root_volume_size_gb" {
  description = "Root EBS volume of the monitoring server in GB (OS and Docker images)."
  type        = number
  default     = 20
}

variable "monitoring_data_volume_size_gb" {
  description = "EBS volume for Prometheus history and Grafana's database, in GB. 20 GB holds 90 days for a handful of servers."
  type        = number
  default     = 20
}

variable "monitoring_port" {
  description = "Port of the monitoring gateway (Grafana and the admin page) on the monitoring server, open to the ALB only."
  type        = number
  default     = 3000
}

variable "monitoring_instance_name" {
  description = "Name tag of the monitoring server's EC2 instance; null: <name>-monitoring, like its other resources."
  type        = string
  default     = null
}

variable "monitoring_public_path" {
  description = "Where the ALB sends visitors of the monitoring hostname's / without a Grafana session: the shared status dashboard. The token is stack/grafana/public.json in sensein/monitor-braibkb-services."
  type        = string
  default     = "/public-dashboards/f7a3af585e734edc821110b2f37dd22d"
}
