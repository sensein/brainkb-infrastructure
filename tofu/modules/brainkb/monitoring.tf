# A small server for monitoring: Prometheus and Grafana (sensein/monitor-braibkb-services), set up by
# pyinfra/monitoring.py. The public sees a status page at monitoring_hostname through this ALB; signed-in
# people (BrainKB sign-in) see all of Grafana. It scrapes the app and graph servers' metrics agents over the
# private network; nothing else reaches those ports.

locals {
  monitoring_name = "${local.name}-monitoring"
  # arm64 for Graviton types (t4g, ...), x86_64 otherwise.
  monitoring_arch   = var.enable_monitoring_server ? (contains(data.aws_ec2_instance_type.monitoring[0].supported_architectures, "arm64") ? "arm64" : "x86_64") : null
  monitoring_ami_id = var.enable_monitoring_server ? coalesce(var.monitoring_ami_id, data.aws_ami.ubuntu_monitoring[0].id) : null

  # Metrics agent ports the monitoring server scrapes: node-exporter (host), cAdvisor (containers),
  # postgres-exporter (PostgreSQL, app server only).
  agent_ports = { node = 9100, containers = 9102 }
}

data "aws_ec2_instance_type" "monitoring" {
  count         = var.enable_monitoring_server ? 1 : 0
  instance_type = var.monitoring_instance_type
}

data "aws_ami" "ubuntu_monitoring" {
  count       = var.enable_monitoring_server ? 1 : 0
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd*/ubuntu-jammy-22.04-${local.monitoring_arch == "arm64" ? "arm64" : "amd64"}-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

data "aws_subnet" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0
  id    = var.subnet_ids[0]
}

resource "terraform_data" "monitoring_arch" {
  count = var.enable_monitoring_server ? 1 : 0
  input = local.monitoring_arch
}

# ---- Network ------------------------------------------------------------------

resource "aws_security_group" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  name        = local.monitoring_name
  description = "BrainKB ${var.environment} monitoring server. Ingress: Grafana from the ALB only."
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = local.monitoring_name })
}

resource "aws_vpc_security_group_ingress_rule" "monitoring_from_alb" {
  count = var.enable_monitoring_server ? 1 : 0

  security_group_id            = aws_security_group.monitoring[0].id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = var.monitoring_port
  to_port                      = var.monitoring_port
  description                  = "Grafana (through the monitoring gateway), from the ALB"
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "monitoring_egress_all" {
  count = var.enable_monitoring_server ? 1 : 0

  security_group_id = aws_security_group.monitoring[0].id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
  description       = "All outbound (scrapes, health checks of public endpoints, image pulls, BrainKB sign-in)"
  tags              = local.tags
}

# The ALB's egress is limited to its targets' ports (alb.tf), so it needs one more.
resource "aws_vpc_security_group_egress_rule" "alb_to_monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.monitoring[0].id
  ip_protocol                  = "tcp"
  from_port                    = var.monitoring_port
  to_port                      = var.monitoring_port
  description                  = "To the monitoring server"
  tags                         = local.tags
}

# The app server's metrics agent and PostgreSQL exporter, from the monitoring server only.
resource "aws_vpc_security_group_ingress_rule" "app_from_monitoring" {
  # The agents, PostgreSQL's exporter, and each service's own port for its /metrics (the load balancer's
  # targets: the UI, user-management, the query service).
  for_each = var.enable_monitoring_server ? merge(
    local.agent_ports, { postgres = 9187 }, { for t in var.alb_targets : "service-${t.name}" => t.port }
  ) : {}

  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.monitoring[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
  description                  = "Metrics (${each.key}) for the monitoring server"
  tags                         = local.tags
}

# The graph server's metrics agent, and its nginx for the health check (it answers 401 without the login).
resource "aws_vpc_security_group_ingress_rule" "graph_from_monitoring" {
  for_each = var.enable_monitoring_server && var.enable_graph_server ? merge(local.agent_ports, { graph = var.graph_port }) : {}

  security_group_id            = aws_security_group.graph[0].id
  referenced_security_group_id = aws_security_group.monitoring[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
  description                  = "Metrics and health check (${each.key}) for the monitoring server"
  tags                         = local.tags
}

# ---- Server -------------------------------------------------------------------

resource "aws_iam_role" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  name = local.monitoring_name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = local.tags
}

# SSM only: pyinfra connects through Session Manager and writes the settings; the server reads nothing else.
resource "aws_iam_role_policy_attachment" "monitoring_ssm" {
  count = var.enable_monitoring_server ? 1 : 0

  role       = aws_iam_role.monitoring[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  name = local.monitoring_name
  role = aws_iam_role.monitoring[0].name
  tags = local.tags
}

resource "aws_instance" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  ami                    = local.monitoring_ami_id
  instance_type          = var.monitoring_instance_type
  subnet_id              = var.subnet_ids[0]
  vpc_security_group_ids = [aws_security_group.monitoring[0].id]
  iam_instance_profile   = aws_iam_instance_profile.monitoring[0].name
  key_name               = var.ssh_key_name

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required" # IMDSv2 required
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.monitoring_root_volume_size_gb
    encrypted   = true
  }

  tags = merge(local.tags, { Name = coalesce(var.monitoring_instance_name, var.instance_name_prefix != null ? "${var.instance_name_prefix}-monitoring" : local.monitoring_name) })

  lifecycle {
    # As for the app server (compute.tf): keep the image it was launched with.
    ignore_changes       = [ami]
    replace_triggered_by = [terraform_data.monitoring_arch]
  }
}

# Prometheus history, Grafana's database (people, settings) and what admins set on /manage. Its own disk,
# so a replaced server keeps them. PyInfra formats it on first use and mounts it at /data/monitoring.
resource "aws_ebs_volume" "monitoring_data" {
  count = var.enable_monitoring_server ? 1 : 0

  availability_zone = data.aws_subnet.monitoring[0].availability_zone
  type              = "gp3"
  size              = var.monitoring_data_volume_size_gb
  encrypted         = true

  tags = merge(local.tags, { Name = "${local.monitoring_name}-data" })

  lifecycle {
    # To delete it on purpose (enable_monitoring_server = false), remove this line first.
    prevent_destroy = true
  }
}

resource "aws_volume_attachment" "monitoring_data" {
  count = var.enable_monitoring_server ? 1 : 0

  device_name = "/dev/sdf" # shows up as an NVMe device; PyInfra finds it by volume ID
  volume_id   = aws_ebs_volume.monitoring_data[0].id
  instance_id = aws_instance.monitoring[0].id
}

# ---- Load balancer, certificate, DNS ------------------------------------------

resource "aws_lb_target_group" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  name        = "${local.name}-monitoring"
  port        = var.monitoring_port
  protocol    = "HTTP"
  target_type = "instance"
  vpc_id      = var.vpc_id

  health_check {
    path                = "/api/health" # Grafana's
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 30
    timeout             = 5
    matcher             = "200"
  }

  tags = merge(local.tags, { Name = "${local.name}-monitoring" })
}

resource "aws_lb_target_group_attachment" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  target_group_arn = aws_lb_target_group.monitoring[0].arn
  target_id        = aws_instance.monitoring[0].id
  port             = var.monitoring_port
}

# Three rules, ahead of the app's (100 and up): "/" for a signed-in visitor (Grafana session cookie) goes to
# Grafana, "/" for anyone else to the public status page, everything else under the hostname to Grafana.
resource "aws_lb_listener_rule" "monitoring_signed_in" {
  count = var.enable_monitoring_server ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 90

  condition {
    host_header { values = [var.monitoring_hostname] }
  }
  condition {
    path_pattern { values = ["/"] }
  }
  condition {
    http_header {
      http_header_name = "Cookie"
      values           = ["*grafana_session=*"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.monitoring[0].arn
  }

  tags = local.tags
}

resource "aws_lb_listener_rule" "monitoring_public" {
  count = var.enable_monitoring_server ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 91

  condition {
    host_header { values = [var.monitoring_hostname] }
  }
  condition {
    path_pattern { values = ["/"] }
  }

  action {
    type = "redirect"
    redirect {
      path        = var.monitoring_public_path
      status_code = "HTTP_302"
    }
  }

  tags = local.tags
}

resource "aws_lb_listener_rule" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 92

  condition {
    host_header { values = [var.monitoring_hostname] }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.monitoring[0].arn
  }

  tags = local.tags
}

# A certificate of its own, added to the listener, so the app's certificate (dns.tf) is left as it is.
resource "aws_acm_certificate" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  domain_name       = var.monitoring_hostname
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = merge(local.tags, { Name = local.monitoring_name })
}

resource "aws_route53_record" "monitoring_cert_validation" {
  for_each = var.enable_monitoring_server ? {
    for dvo in aws_acm_certificate.monitoring[0].domain_validation_options :
    dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  } : {}

  allow_overwrite = var.dns_allow_overwrite
  name            = each.value.name
  records         = [each.value.record]
  ttl             = 60
  type            = each.value.type
  zone_id         = var.hosted_zone_id
}

resource "aws_acm_certificate_validation" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  certificate_arn         = aws_acm_certificate.monitoring[0].arn
  validation_record_fqdns = [for record in aws_route53_record.monitoring_cert_validation : record.fqdn]
}

resource "aws_lb_listener_certificate" "monitoring" {
  count = var.enable_monitoring_server ? 1 : 0

  listener_arn    = aws_lb_listener.https.arn
  certificate_arn = aws_acm_certificate_validation.monitoring[0].certificate_arn
}

resource "aws_route53_record" "monitoring" {
  count = var.enable_monitoring_server && var.create_app_dns_records ? 1 : 0

  allow_overwrite = var.dns_allow_overwrite
  zone_id         = var.hosted_zone_id
  name            = var.monitoring_hostname
  type            = "A"

  alias {
    name                   = aws_lb.app.dns_name
    zone_id                = aws_lb.app.zone_id
    evaluate_target_health = false
  }
}

# ---- A QLever server outside this stack (qlever_instance_id) ------------------------------------------
# It's in another VPC, so the monitoring server reaches it on its public IP: the API's health on port 80
# and the metrics agent on 9100-9102 (node, API, containers), which only the monitoring
# server's Elastic IP may open. The rule is tofu's own, next to the ones that server's CloudFormation
# stack manages, which leaves it alone.

# A fixed address only for the QLever server outside this stack, whose security group lets this address in.
# Without one (qlever_instance_id null) the server keeps the subnet's ordinary public IP: the account's
# Elastic IPs are limited (5 by default, at the limit on 2026-12-17).
resource "aws_eip" "monitoring" {
  count = length(data.aws_instance.qlever)

  domain   = "vpc"
  instance = aws_instance.monitoring[0].id
  tags     = merge(local.tags, { Name = local.monitoring_name })
}

data "aws_instance" "qlever" {
  count       = var.enable_monitoring_server && var.qlever_instance_id != null ? 1 : 0
  instance_id = var.qlever_instance_id
}

resource "aws_vpc_security_group_ingress_rule" "qlever_from_monitoring" {
  count = length(data.aws_instance.qlever)

  security_group_id = sort(data.aws_instance.qlever[0].vpc_security_group_ids)[0]
  ip_protocol       = "tcp"
  from_port         = 9100
  to_port           = 9102
  cidr_ipv4         = "${aws_eip.monitoring[0].public_ip}/32"
  description       = "Metrics for the BrainKB ${var.environment} monitoring server"
  tags              = local.tags
}

# The API's health check (port 80), which that stack opens only to its own allowed ranges.
resource "aws_vpc_security_group_ingress_rule" "qlever_api_from_monitoring" {
  count = length(data.aws_instance.qlever)

  security_group_id = sort(data.aws_instance.qlever[0].vpc_security_group_ids)[0]
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "${aws_eip.monitoring[0].public_ip}/32"
  description       = "API health check for the BrainKB ${var.environment} monitoring server"
  tags              = local.tags
}
