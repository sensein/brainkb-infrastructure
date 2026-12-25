# sandbox.brainkb.org (2026-12-17): the same setup as test (tofu/environments/test) as of infra #29,
# #31 and #32, as an environment of its own. It replaced the old hand-built sandbox (sandbox-alb), whose
# DNS names it took over.
#
# "sandbox2" in AWS names (brainkb-sandbox2-*), its state key and its SSM path (/brainkb/sandbox2):
# "sandbox" is still taken by test's resources (tofu/environments/test), which can't be renamed
# without replacing them.
module "brainkb" {
  source = "../../modules/brainkb"

  environment       = "sandbox2"
  vpc_id            = var.vpc_id
  subnet_ids        = var.subnet_ids
  instance_type     = var.instance_type
  ssh_key_name      = var.ssh_key_name
  ssh_allowed_cidrs = var.ssh_allowed_cidrs
  hosted_zone_id    = var.hosted_zone_id

  # The module's 30 GB default ran out on the first backend build: the
  # brainkb-unified image pulls in several GB of NVIDIA/CUDA Python
  # wheels, and the build briefly needs room for both the packed and the
  # unpacked layers. Production's root volume is 120 GB. Growing this is
  # an in-place EBS change; the filesystem then needs growpart +
  # resize2fs on the host (see sandbox/new-server-setup.md).
  root_volume_size_gb = 100

  # Same ports as production. The +10000 shift (13000, 18004, ...) was
  # only needed while sandbox shared prod's EC2; on its own instance
  # there's nothing to collide with.
  ui_port      = 3000
  backend_port = 8000

  alb_targets         = var.alb_targets
  dns_allow_overwrite = var.dns_allow_overwrite

  create_app_dns_records = var.create_app_dns_records

  instance_name_prefix      = var.instance_name_prefix
  enable_graph_server       = var.enable_graph_server
  qlever_instance_id        = var.qlever_instance_id
  mcp_url                   = var.mcp_url
  enable_mcp                = var.enable_mcp
  sso_extra_return_urls     = var.sso_extra_return_urls
  mcp_hostname              = var.mcp_hostname
  graph_instance_type       = var.graph_instance_type
  graph_data_volume_size_gb = var.graph_data_volume_size_gb
  graph_port                = var.graph_port
  graph_postgres_port       = var.graph_postgres_port
  graph_api_allowed_cidrs   = var.graph_api_allowed_cidrs

  enable_monitoring_server = var.enable_monitoring_server
  monitoring_hostname      = var.monitoring_hostname
  monitoring_instance_type = var.monitoring_instance_type
  monitoring_instance_name = var.monitoring_instance_name

  enable_data_bucket = var.enable_data_bucket
  enable_fsx         = var.enable_fsx
  # PERSISTENT_2: the FSx <-> S3 data repository association needs it.
  fsx_deployment_type = "PERSISTENT_2"
}
