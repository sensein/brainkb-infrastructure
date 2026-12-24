variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-east-2"
}

variable "vpc_id" {
  description = "VPC to place sandbox resources in. Values live in sandbox.tfvars."
  type        = string
}

variable "subnet_ids" {
  description = "Subnet IDs. Values live in sandbox.tfvars."
  type        = list(string)
}

variable "instance_type" {
  description = "EC2 instance type for sandbox."
  type        = string
  default     = "t3.medium"
}

variable "ssh_key_name" {
  description = "EC2 key pair name. Value in sandbox.tfvars."
  type        = string
}

variable "ssh_allowed_cidrs" {
  description = "Operator IPs allowed to SSH. Leave empty here and set via a local sandbox.auto.tfvars (gitignored) or TF_VAR_ssh_allowed_cidrs env var — never commit personal IPs."
  type        = list(string)
  default     = []
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone ID for brainkb.org. Value in sandbox.tfvars."
  type        = string
}

variable "alb_targets" {
  description = "ALB routing targets — see the brainkb module's alb_targets variable. Set in sandbox.tfvars."
  type = list(object({
    name              = string
    hostname          = string
    port              = number
    health_check_path = optional(string, "/")
  }))
}

variable "create_app_dns_records" {
  description = "If true, publish the sandbox hostnames (test.brainkb.org etc.) as Route 53 records pointing at the ALB. False in sandbox.tfvars until the team is ready for them to go live."
  type        = bool
  default     = false
}

variable "dns_allow_overwrite" {
  description = "If true, Route 53 records may replace existing records with the same name+type. False in sandbox.tfvars: the test.* hostnames are new, so an existing record means a name clash."
  type        = bool
  default     = false
}

variable "enable_data_bucket" {
  description = "If true, create the S3 data bucket for nightly graph backups, with or without FSx."
  type        = bool
  default     = false
}

variable "enable_fsx" {
  description = "If true, sandbox provisions FSx for Lustre + a linked S3 bucket. Defaults to false — sandbox uses a Docker named volume per bootstrap.md."
  type        = bool
  default     = false
}

variable "instance_name_prefix" {
  description = "Names of the servers' instances: <prefix>-app, -graph, -monitoring (see the brainkb module). Set in sandbox.tfvars."
  type        = string
  default     = null
}

variable "enable_graph_server" {
  description = "If true, the graph database runs on a server of its own — see the brainkb module's enable_graph_server. Set in sandbox.tfvars."
  type        = bool
  default     = false
}

variable "sso_extra_return_urls" {
  description = "Sign-in callbacks of monitoring servers outside this stack — see the brainkb module's sso_extra_return_urls. Set in sandbox.tfvars."
  type        = list(string)
  default     = []
}

variable "enable_mcp" {
  description = "If true, run the MCP server on the app server — see the brainkb module's enable_mcp. Set in sandbox.tfvars."
  type        = bool
  default     = false
}

variable "mcp_hostname" {
  description = "Public hostname of the MCP server — see the brainkb module's mcp_hostname."
  type        = string
  default     = null
}

variable "mcp_url" {
  description = "Base URL of the sandbox's BrainKB MCP server, checked by the monitoring server — see the brainkb module's mcp_url. Set in sandbox.tfvars."
  type        = string
  default     = null
}

variable "qlever_instance_id" {
  description = "A QLever server outside this stack for the monitoring server to watch — see the brainkb module's qlever_instance_id. Set in sandbox.tfvars."
  type        = string
  default     = null
}

variable "graph_instance_type" {
  description = "EC2 instance type for the graph server."
  type        = string
  default     = "t3.medium"
}

variable "graph_data_volume_size_gb" {
  description = "EBS volume for the graph store in GB — see the brainkb module's graph_data_volume_size_gb."
  type        = number
  default     = 30
}

variable "graph_port" {
  description = "Port of the graph database's API on the graph server — see the brainkb module's graph_port."
  type        = number
  default     = 7878
}

variable "graph_api_allowed_cidrs" {
  description = "Operator IPs (x.x.x.x/32) that may reach the graph database API on the graph server, for testing. Set locally in sandbox.auto.tfvars (gitignored), not here."
  type        = list(string)
  default     = []
}

variable "graph_postgres_port" {
  description = "Port of PostgreSQL on the graph server, or null for none — see the brainkb module's graph_postgres_port."
  type        = number
  default     = null
}

variable "enable_monitoring_server" {
  description = "If true, monitoring (Prometheus and Grafana) runs on a small server of its own — see the brainkb module's enable_monitoring_server. Set in sandbox.tfvars."
  type        = bool
  default     = false
}

variable "monitoring_hostname" {
  description = "Hostname of the status page and Grafana. Set in sandbox.tfvars."
  type        = string
  default     = null
}

variable "monitoring_instance_type" {
  description = "EC2 instance type for the monitoring server."
  type        = string
  default     = "t4g.small"
}

variable "monitoring_instance_name" {
  description = "Name tag of the monitoring server's instance — see the brainkb module's monitoring_instance_name. Set in sandbox.tfvars."
  type        = string
  default     = null
}
