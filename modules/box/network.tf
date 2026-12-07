# req-tap-aws-network: the box takes TCP 443 only, only from the ALB's security group, and sends TCP
# 443 only. DNS and time use the VPC resolver and Amazon Time Sync, which need no rule.

resource "aws_security_group" "alb" {
  name        = "${var.name_prefix}-alb"
  description = "TAP ${var.name_prefix}: ALB, HTTPS from declared client ranges"
  vpc_id      = var.network.vpc_id
  tags        = merge(local.tags, { Name = "${var.name_prefix}-alb" })
}

resource "aws_vpc_security_group_ingress_rule" "alb_https_in" {
  for_each          = toset(var.network.alb_client_cidrs)
  security_group_id = aws_security_group.alb.id
  description       = "HTTPS from a declared client range"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
  tags              = local.tags
}

# declaration.ingress: the ranges an internet-facing ALB admits ("any" = 0.0.0.0/0). The in-VPC client
# ranges above are kept but no longer reach a public ALB: its name resolves to public addresses even inside
# the VPC, so in-VPC traffic (an SSM port forward from the box included) leaves through the NAT gateway and
# arrives from the NAT's public address. List that address in ingress if in-VPC clients need the front door.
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
