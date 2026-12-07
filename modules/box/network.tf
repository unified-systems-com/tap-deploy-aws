# req-tap-aws-network: the box takes TCP 443 only, only from the ALB's security group, and sends TCP
# 443 only. DNS and time use the VPC resolver and Amazon Time Sync, which need no rule.

resource "aws_security_group" "alb" {
  # The name follows the exposure, and the group is created before the old one is destroyed: replacing it
  # in place deadlocked on x1 (2026-12-07), because the box's inbound rule still referenced the old group
  # when Terraform tried to delete it. An internal box keeps its old name, so it is not churned.
  name = local.ingress_public ? "${var.name_prefix}-alb-public" : "${var.name_prefix}-alb"
  # The internal wording is kept byte-for-byte: a security group's description forces replacement, so an
  # internal box must not be churned by this change (AI review of tap-deploy-aws PR 4).
  description = local.ingress_public ? "TAP ${var.name_prefix}: internet-facing ALB, HTTPS from declared ingress ranges only" : "TAP ${var.name_prefix}: internal ALB, HTTPS from declared client ranges"
  vpc_id      = var.network.vpc_id
  tags        = merge(local.tags, { Name = "${var.name_prefix}-alb" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "alb_https_in" {
  # In-VPC client ranges apply only to an internal ALB. On a public ALB the allow-list is declaration.ingress
  # and nothing else: security-group rules are additive, so keeping these would widen it (AI review, PR 4).
  for_each          = local.ingress_public ? toset([]) : toset(var.network.alb_client_cidrs)
  security_group_id = aws_security_group.alb.id
  description       = "HTTPS from a declared client range"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
  tags              = local.tags
}

# declaration.ingress: the only ranges an internet-facing ALB admits ("any" = 0.0.0.0/0). A public ALB's
# name resolves to public addresses even inside the VPC, so in-VPC traffic (an SSM port forward from the
# box included) leaves through the NAT gateway and arrives from the NAT's public address. List that address
# in ingress if in-VPC clients need the front door.
resource "aws_vpc_security_group_ingress_rule" "alb_https_public" {
  for_each          = toset(local.ingress_public_cidrs)
  security_group_id = aws_security_group.alb.id
  description       = var.ingress == "any" ? "HTTPS from anywhere (ingress: any)" : "HTTPS from a declared public range (ingress)"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "alb_to_box" {
  security_group_id            = aws_security_group.alb.id
  description                  = "HTTPS to the box (re-encrypted backend hop)"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.box.id
  tags                         = local.tags
}

resource "aws_security_group" "box" {
  name        = "${var.name_prefix}-box"
  description = "TAP ${var.name_prefix}: the box, 443 in from the ALB only, 443 out only"
  vpc_id      = var.network.vpc_id
  tags        = merge(local.tags, { Name = "${var.name_prefix}-box" })
}

resource "aws_vpc_security_group_ingress_rule" "box_https_from_alb" {
  security_group_id            = aws_security_group.box.id
  description                  = "HTTPS from the ALB only (req-tap-aws-tls-8)"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.alb.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "box_https_out" {
  security_group_id = aws_security_group.box.id
  description       = "Outbound TCP 443 only (req-tap-aws-network-4)"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}
