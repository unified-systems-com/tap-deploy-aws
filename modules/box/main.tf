data "aws_partition" "current" {}
data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

data "aws_subnet" "box" {
  id = var.network.box_subnet_id
}

data "aws_subnet" "alb" {
  for_each = toset(var.network.alb_subnet_ids)
  id       = each.value
}

# The stock image AWS publishes for the declared release, resolved at plan time and recorded in the
# plan (req-tap-aws-shape). AL2027 is published under a preview name until it is generally available.
data "aws_ssm_parameter" "ami" {
  name = local.ami_parameter[var.os.release]
}

locals {
  # Declared null = no break-glass role (variables.tf access.break_glass).
  break_glass = var.access.break_glass != null

  partition = data.aws_partition.current.partition
  account   = data.aws_caller_identity.current.account_id
  region    = data.aws_region.current.region

  ami_parameter = {
    al2027 = "/aws/service/ami-amazon-linux-latest/al2027-preview-ami-kernel-default-${var.os.architecture}"
    al2023 = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-${var.os.architecture}"
  }

  customer_key = var.kms.mode == "customer" ? var.kms.key_arn : null

  tags = merge(var.tags, {
    "tap:installation" = var.name_prefix
  })

  # The tap-nginx ALB health path: answered by tap-nginx from its own configuration, never forwarded
  # to TAP (req-tap-aws-tls-9). Matches the tap-nginx image (tap PR 1637).
  alb_health_path = "/.tap-nginx/alive"

  secret_arn_prefix = "arn:${local.partition}:secretsmanager:${local.region}:${local.account}:secret:${var.secrets.prefix}"
}
