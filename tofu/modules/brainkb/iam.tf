resource "aws_iam_role" "app" {
  name = "${local.name}-app"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Principal = {
        Service = "ec2.amazonaws.com"
      }
      Action = "sts:AssumeRole"
    }]
  })

  tags = local.tags
}

# SSM Session Manager access — lets us reach the host without SSH, and
# lets the host talk back to Systems Manager. This is what makes the
# empty ssh_allowed_cidrs default workable: connect via SSM instead of
# opening :22. Matches decisions.md §5's phased plan.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# Nightly graph backups: the server holding the graph writes them to
# backups/ in the data bucket, and can read them back for a restore. Nothing
# else in the bucket. That's the graph server when there is one (graph.tf),
# otherwise the app server.
locals {
  backups_policy = local.data_bucket_enabled ? jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject"]
        Resource = "${aws_s3_bucket.data[0].arn}/backups/*"
      },
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.data[0].arn
        Condition = { StringLike = { "s3:prefix" = ["backups/*"] } }
      },
    ]
  }) : null
}

resource "aws_iam_role_policy" "backups" {
  count = local.data_bucket_enabled && !var.enable_graph_server ? 1 : 0

  name   = "${local.name}-backups"
  role   = aws_iam_role.app.id
  policy = local.backups_policy
}

resource "aws_iam_role_policy" "graph_backups" {
  count = local.data_bucket_enabled && var.enable_graph_server ? 1 : 0

  name   = "${local.graph_name}-backups"
  role   = aws_iam_role.graph[0].id
  policy = local.backups_policy
}

# PostgreSQL on the graph server (graph_postgres_port) sends its backups to
# postgres/ in the data bucket: changes continuously and a full copy daily
# (WAL-G, in sensein/qlever_database). It removes old backups itself, so it
# may delete there; the bucket keeps deleted versions for a while. postgres/
# is outside the expiry rule for backups/, so S3 never removes the newest
# full copy on its own.
resource "aws_iam_role_policy" "graph_postgres_backups" {
  count = local.data_bucket_enabled && var.enable_graph_server && var.graph_postgres_port != null ? 1 : 0

  name = "${local.graph_name}-postgres-backups"
  role = aws_iam_role.graph[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.data[0].arn}/postgres/*"
      },
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.data[0].arn
        Condition = { StringLike = { "s3:prefix" = ["postgres/*"] } }
      },
    ]
  })
}

resource "aws_iam_instance_profile" "app" {
  name = "${local.name}-app"
  role = aws_iam_role.app.name
  tags = local.tags
}
