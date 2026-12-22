# req-tap-aws-tls: an internal ALB holds the ACM certificate and re-encrypts to tap-nginx on the box,
# which serves a key it mints for itself at every start (tls.backend = tls-self-issued). Nothing is
# exported and nothing is installed on the box.

resource "aws_acm_certificate" "this" {
  count             = var.tls.certificate.request ? 1 : 0
  domain_name       = var.hostname
  validation_method = "DNS"
  key_algorithm     = "EC_secp384r1" # P-384 (tap#1492)
  tags              = merge(local.tags, { Name = var.hostname })

  lifecycle {
    create_before_destroy = true
  }
}

# Waits until the validation record exists in the public zone. Without box.public_zone the operator creates
# it from the acm_validation_records output; with one, the module writes it below.
resource "aws_acm_certificate_validation" "this" {
  count           = var.tls.certificate.request ? 1 : 0
  certificate_arn = aws_acm_certificate.this[0].arn
  # With a declared public zone the module writes the validation records itself, so issuance completes
  # unattended; without one, the operator creates the acm_validation_records output by hand.
  validation_record_fqdns = var.public_zone == null ? null : [for r in aws_route53_record.acm_validation : r.fqdn]
}

# declaration-adjacent box.public_zone: the box's public records, written into a zone the operator owns.
data "aws_route53_zone" "public" {
  count   = var.public_zone == null ? 0 : 1
  zone_id = var.public_zone.zone_id
}

resource "aws_route53_record" "acm_validation" {
  for_each = var.public_zone != null && var.tls.certificate.request ? {
    for o in aws_acm_certificate.this[0].domain_validation_options : o.domain_name => o
  } : {}
  zone_id = var.public_zone.zone_id
  name    = each.value.resource_record_name
  type    = each.value.resource_record_type
  records = [each.value.resource_record_value]
  ttl     = 300
  # No allow_overwrite: an existing record of the same name (another certificate's validation, or a leftover)
  # fails the apply instead of being taken over and later deleted (AI review of PR 5). Remove a stale one
  # deliberately.
}

resource "aws_route53_record" "public_hostname" {
  count   = var.public_zone == null ? 0 : 1
  zone_id = var.public_zone.zone_id
  name    = var.hostname
  type    = "A"

  alias {
    name                   = aws_lb.this.dns_name
    zone_id                = aws_lb.this.zone_id
    evaluate_target_health = false
  }

  lifecycle {
    precondition {
      condition     = !data.aws_route53_zone.public[0].private_zone
      error_message = "public_zone names a private hosted zone; it must be a public zone (clients outside the VPC and ACM's validation must see the records)."
    }
    precondition {
      condition     = local.ingress_public
      error_message = "public_zone publishes the ALB in public DNS, but ingress is \"internal\": an internal ALB's private addresses do not belong in a public zone."
    }
    precondition {
      condition     = var.hostname == trimsuffix(data.aws_route53_zone.public[0].name, ".") || endswith(var.hostname, ".${trimsuffix(data.aws_route53_zone.public[0].name, ".")}")
      error_message = "hostname is not inside the declared public zone."
    }
  }
}

locals {
  certificate_arn = var.tls.certificate.request ? aws_acm_certificate_validation.this[0].certificate_arn : var.tls.certificate.existing_arn
}

locals {
  # declaration.ingress (aws-box Q138b): "internal" keeps today's internal ALB; a CIDR list or "any"
  # makes it internet-facing, admitting only those ranges ("any" = 0.0.0.0/0) on 443.
  ingress_public = var.ingress != "internal"
  ingress_public_cidrs = var.ingress == "any" ? ["0.0.0.0/0"] : (
    var.ingress == "internal" ? [] : tolist(var.ingress)
  )
}

# A public ALB needs subnets whose default route is an internet gateway; checked at plan time so a
# private subnet is refused before anything is created.
# A subnet with no explicit association uses the VPC's main route table; the lookup covers both, so a
# public subnet that inherits the main table is not refused (AI review of PR 4).
data "aws_route_tables" "alb_subnet_explicit" {
  for_each = local.ingress_public ? toset(var.network.alb_subnet_ids) : toset([])
  vpc_id   = var.network.vpc_id
  filter {
    name   = "association.subnet-id"
    values = [each.value]
  }
}

data "aws_route_table" "vpc_main" {
  count  = local.ingress_public ? 1 : 0
  vpc_id = var.network.vpc_id
  filter {
    name   = "association.main"
    values = ["true"]
  }
}

data "aws_route_table" "alb_subnet" {
  for_each       = data.aws_route_tables.alb_subnet_explicit
  route_table_id = length(each.value.ids) > 0 ? each.value.ids[0] : data.aws_route_table.vpc_main[0].id
}

resource "aws_lb" "this" {
  name                       = "${var.name_prefix}-alb"
  internal                   = !local.ingress_public
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb.id]
  subnets                    = var.network.alb_subnet_ids
  drop_invalid_header_fields = true
  # The timeout chain (aws-box Q86a, 2026-12-04): gunicorn 60s < tap-nginx upstream read 65s < this
  # ALB idle 70s < tap-nginx keepalive 75s. Each hop outlasts the one behind it, so the ALB never reuses
  # a connection tap-nginx has just closed, and nginx never cuts a request gunicorn is still answering.
  idle_timeout = 70
  tags         = local.tags

  lifecycle {
    precondition {
      condition = alltrue([
        for s, rt in data.aws_route_table.alb_subnet :
        anytrue([for r in rt.routes : r.cidr_block == "0.0.0.0/0" && startswith(r.gateway_id, "igw-")])
      ])
      error_message = "ingress makes the ALB internet-facing, but a network.alb_subnet_ids subnet has no default route to an internet gateway; use public subnets."
    }
  }
}

resource "aws_lb_target_group" "box" {
  name        = "${var.name_prefix}-box"
  port        = 443
  protocol    = "HTTPS"
  vpc_id      = var.network.vpc_id
  target_type = "instance"
  tags        = local.tags

  health_check {
    protocol = "HTTPS"
    path     = local.alb_health_path
    matcher  = "200"
  }
}

resource "aws_lb_target_group_attachment" "box" {
  target_group_arn = aws_lb_target_group.box.arn
  target_id        = aws_instance.box.id
  port             = 443
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  # FIPS policy when fips is declared: TLS terminates in AWS-LC (req-tap-aws-tls).
  ssl_policy      = var.fips ? "ELBSecurityPolicy-TLS13-1-2-FIPS-2023-04" : "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn = local.certificate_arn
  tags            = local.tags

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.box.arn
  }
}

# The hostname resolves only inside the VPC.
resource "aws_route53_zone" "private" {
  count = var.private_zone.create ? 1 : 0
  name  = var.hostname
  tags  = local.tags

  vpc {
    vpc_id = var.network.vpc_id
  }
}

locals {
  zone_id = var.private_zone.create ? aws_route53_zone.private[0].zone_id : var.private_zone.existing_zone_id
}

resource "aws_route53_record" "hostname" {
  zone_id = local.zone_id
  name    = var.hostname
  type    = "A"

  alias {
    name                   = aws_lb.this.dns_name
    zone_id                = aws_lb.this.zone_id
    evaluate_target_health = false
  }
}
