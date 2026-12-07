# req-tap-aws-shape, -provision, -imds, -data-volume.

resource "aws_instance" "box" {
  ami                         = data.aws_ssm_parameter.ami.insecure_value
  instance_type               = var.instance_type
  subnet_id                   = var.network.box_subnet_id
  vpc_security_group_ids      = [aws_security_group.box.id]
  iam_instance_profile        = aws_iam_instance_profile.instance.name
  associate_public_ip_address = false
  monitoring                  = false

  # User-data is a bootstrap: it carries no secret, only the deploy commit and the non-secret
  # declaration (req-tap-aws-provision).
  user_data = templatefile("${path.module}/templates/user-data.sh.tftpl", {
    deploy_repo_url      = var.bootstrap.deploy_repo_url
    deploy_commit        = var.bootstrap.deploy_commit
    declaration_json_b64 = base64encode(var.bootstrap.declaration_json)
    # Facts about the account the host tools need and the declaration does not carry. Not secret.
    box_facts_json_b64 = base64encode(jsonencode({
      app_secrets_role_arn = aws_iam_role.app_secrets.arn
      installation         = var.name_prefix
      region               = local.region
      # tap-nginx believes X-Forwarded-For only from these (TAP_NGINX_TRUSTED_PROXY_CIDRS). Read once at
      # launch like all user-data; moving the ALB to other subnets needs a replacement or a pushed fact.
      alb_subnet_cidrs = [for s in data.aws_subnet.alb : s.cidr_block]
    }))
  })

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = var.imds.containers == "denied" ? 1 : 2
    instance_metadata_tags      = "disabled"
  }

  root_block_device {
    volume_size           = var.root_volume.size_gib
    volume_type           = var.root_volume.type
    encrypted             = true
    kms_key_id            = local.customer_key
    delete_on_termination = true
    tags                  = merge(local.tags, { Name = "${var.name_prefix}-root" })
  }

  tags        = merge(local.tags, { Name = var.name_prefix })
  volume_tags = null

  # First boot reads its secrets at launch (the boot-repo token first, then SECRET_KEY and the IdP
  # client), and the apply that launches the instance is the one that writes them. Launch only after
  # every value exists, so one unattended apply reaches sign-in with no race and no retry loop.
  depends_on = [
    aws_secretsmanager_secret_version.generated,
    aws_secretsmanager_secret_version.input,
    aws_secretsmanager_secret_policy.entry,
  ]

  lifecycle {
    # User-data is read once at launch; a later change reaches the host only through a pushed play
    # (req-tap-aws-provision-4). The image is resolved at launch; host updates are in place
    # (req-tap-aws-os-update), and replacement is a deliberate run, never a side effect of a newer
    # image appearing in the SSM parameter.
    ignore_changes = [user_data, ami]

    # The image is chosen by os.architecture and the size by instance_type; EC2 refuses a mismatch
    # only at launch, so the plan checks it (an arm64 t4g with an x86_64 image, say).
    precondition {
      condition     = contains(data.aws_ec2_instance_type.box.supported_architectures, var.os.architecture)
      error_message = "instance_type ${var.instance_type} supports ${join(", ", data.aws_ec2_instance_type.box.supported_architectures)}, not os.architecture ${var.os.architecture}."
    }
  }
}

data "aws_ec2_instance_type" "box" {
  instance_type = var.instance_type
}

resource "aws_ebs_volume" "data" {
  availability_zone = data.aws_subnet.box.availability_zone
  size              = var.data_volume.size_gib
  type              = var.data_volume.type
  iops              = var.data_volume.iops
  throughput        = var.data_volume.throughput
  encrypted         = true
  kms_key_id        = local.customer_key
  tags              = merge(local.tags, { Name = "${var.name_prefix}-data", "tap:volume" = "data" })
}

resource "aws_ebs_volume" "plugin_data" {
  availability_zone = data.aws_subnet.box.availability_zone
  size              = var.plugin_data_volume.size_gib
  type              = var.plugin_data_volume.type
  iops              = var.plugin_data_volume.iops
  throughput        = var.plugin_data_volume.throughput
  encrypted         = true
  kms_key_id        = local.customer_key
  tags              = merge(local.tags, { Name = "${var.name_prefix}-plugin-data", "tap:volume" = "plugin-data" })
}

resource "aws_volume_attachment" "data" {
  # The playbook finds the volume by its EBS volume id (the NVMe serial), not by this name.
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.box.id
}

resource "aws_volume_attachment" "plugin_data" {
  # Mounted by filesystem label inside the data volume's plugin-data/ directory.
  device_name = "/dev/sdg"
  volume_id   = aws_ebs_volume.plugin_data.id
  instance_id = aws_instance.box.id
}
