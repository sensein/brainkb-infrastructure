# BrainKB's MCP server (sensein/brainkb_mcp) on the app server (decided 2026-12-16), so each environment
# has its own next to its own backend: mcp_hostname on this ALB, forwarded to mcp_port, which pyinfra/app.py
# runs it on. A certificate of its own on the listener, so adding it leaves the app's certificate (dns.tf)
# as it is. Its Prometheus metrics are on mcp_metrics_port, open to the monitoring server only (never
# through the ALB).

# The VPC's range: the ALB's source addresses (they change as it scales), whose X-Forwarded-For the MCP
# believes (MCP_TRUSTED_PROXIES), so its per-caller limits see callers, not the ALB.
data "aws_vpc" "mcp" {
  count = var.enable_mcp ? 1 : 0
  id    = var.vpc_id
}

resource "aws_lb_target_group" "mcp" {
  count = var.enable_mcp ? 1 : 0

  name        = "${local.name}-mcp"
  port        = var.mcp_port
  protocol    = "HTTP"
  target_type = "instance"
  vpc_id      = var.vpc_id

  health_check {
    path                = "/healthz" # liveness only; 200 during maintenance too
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 30
    timeout             = 5
    matcher             = "200"
  }

  tags = merge(local.tags, { Name = "${local.name}-mcp" })
}

resource "aws_lb_target_group_attachment" "mcp" {
  count = var.enable_mcp ? 1 : 0

  target_group_arn = aws_lb_target_group.mcp[0].arn
  target_id        = aws_instance.app.id
  port             = var.mcp_port
}

resource "aws_vpc_security_group_egress_rule" "alb_to_mcp" {
  count = var.enable_mcp ? 1 : 0

  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = var.mcp_port
  to_port                      = var.mcp_port
  description                  = "To app on mcp:${var.mcp_port}"
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "app_mcp_from_alb" {
  count = var.enable_mcp ? 1 : 0

  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = var.mcp_port
  to_port                      = var.mcp_port
  description                  = "mcp from ALB"
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "app_mcp_metrics_from_monitoring" {
  count = var.enable_mcp && var.enable_monitoring_server ? 1 : 0

  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.monitoring[0].id
  ip_protocol                  = "tcp"
  from_port                    = var.mcp_metrics_port
  to_port                      = var.mcp_metrics_port
  description                  = "MCP metrics for the monitoring server"
  tags                         = local.tags
}

resource "aws_lb_listener_rule" "mcp" {
  count = var.enable_mcp ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 95

  condition {
    host_header { values = [var.mcp_hostname] }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.mcp[0].arn
  }

  tags = local.tags
}

resource "aws_acm_certificate" "mcp" {
  count = var.enable_mcp ? 1 : 0

  domain_name       = var.mcp_hostname
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = merge(local.tags, { Name = "${local.name}-mcp" })
}

resource "aws_route53_record" "mcp_cert_validation" {
  for_each = var.enable_mcp ? {
    for dvo in aws_acm_certificate.mcp[0].domain_validation_options :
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

resource "aws_acm_certificate_validation" "mcp" {
  count = var.enable_mcp ? 1 : 0

  certificate_arn         = aws_acm_certificate.mcp[0].arn
  validation_record_fqdns = [for record in aws_route53_record.mcp_cert_validation : record.fqdn]
}

resource "aws_lb_listener_certificate" "mcp" {
  count = var.enable_mcp ? 1 : 0

  listener_arn    = aws_lb_listener.https.arn
  certificate_arn = aws_acm_certificate_validation.mcp[0].certificate_arn
}

resource "aws_route53_record" "mcp" {
  count = var.enable_mcp && var.create_app_dns_records ? 1 : 0

  allow_overwrite = var.dns_allow_overwrite
  zone_id         = var.hosted_zone_id
  name            = var.mcp_hostname
  type            = "A"

  alias {
    name                   = aws_lb.app.dns_name
    zone_id                = aws_lb.app.zone_id
    evaluate_target_health = false
  }
}
