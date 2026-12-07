# req-tap-aws-iam: narrow roles. The instance profile never holds GetSecretValue, snapshot or backup
# rights; the app secrets role holds GetSecretValue on the declared prefix and nothing else, and only
# the host's container-credentials service assumes it.

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name               = "${var.name_prefix}-instance"
  description        = "TAP ${var.name_prefix}: instance profile (SSM core, own log group, assume the app secrets role)"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
  tags               = local.tags
}

resource "aws_iam_role_policy_attachment" "instance_ssm_core" {
  count      = contains(var.access.channels, "ssm") ? 1 : 0
  role       = aws_iam_role.instance.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "instance" {
  # The SSM agent writes break-glass session transcripts into the box's own log group.
  statement {
    sid       = "SessionTranscriptWrite"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.sessions.arn}:*"]
  }
  statement {
    sid       = "SessionTranscriptDescribe"
    actions   = ["logs:DescribeLogGroups", "logs:DescribeLogStreams"]
    resources = ["*"]
  }

  # The container-credentials service hands the app containers the app secrets role's credentials.
  statement {
    sid       = "AssumeAppSecretsRole"
    actions   = ["sts:AssumeRole"]
    resources = [aws_iam_role.app_secrets.arn]
  }

  dynamic "statement" {
    for_each = local.customer_key == null ? [] : [1]
    content {
      sid       = "CustomerKeyViaServices"
      actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
      resources = [local.customer_key]
      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values = [
          "ec2.${local.region}.amazonaws.com",
          "ssm.${local.region}.amazonaws.com",
          "logs.${local.region}.amazonaws.com",
        ]
      }
    }
  }

  # The SSM agent decrypts a break-glass session's data key by calling KMS directly, so kms:ViaService
  # is absent and the statement above does not match (code review, 2026-12-07; untested on x1).
  dynamic "statement" {
    for_each = local.customer_key != null && local.break_glass ? [1] : []
    content {
      sid       = "DecryptBreakGlassSession"
      actions   = ["kms:Decrypt"]
      resources = [local.customer_key]
    }
  }
}

resource "aws_iam_role_policy" "instance" {
  name   = "${var.name_prefix}-instance"
  role   = aws_iam_role.instance.id
  policy = data.aws_iam_policy_document.instance.json
}

resource "aws_iam_instance_profile" "instance" {
  name = "${var.name_prefix}-instance"
  role = aws_iam_role.instance.name
  tags = local.tags
}

data "aws_iam_policy_document" "app_secrets_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = [aws_iam_role.instance.arn]
    }
  }
}

resource "aws_iam_role" "app_secrets" {
  name               = "${var.name_prefix}-app-secrets"
  description        = "TAP ${var.name_prefix}: GetSecretValue on ${var.secrets.prefix} only, for the app containers"
  assume_role_policy = data.aws_iam_policy_document.app_secrets_assume.json
  tags               = local.tags
}

data "aws_iam_policy_document" "app_secrets" {
  statement {
    sid       = "ReadDeclaredPrefixOnly"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = ["${local.secret_arn_prefix}*"]
  }

  dynamic "statement" {
    for_each = local.customer_key == null ? [] : [1]
    content {
      sid       = "CustomerKeyViaSecretsManager"
      actions   = ["kms:Decrypt"]
      resources = [local.customer_key]
      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["secretsmanager.${local.region}.amazonaws.com"]
      }
    }
  }
}

resource "aws_iam_role_policy" "app_secrets" {
  name   = "${var.name_prefix}-app-secrets"
  role   = aws_iam_role.app_secrets.id
  policy = data.aws_iam_policy_document.app_secrets.json
}

# Break-glass (req-tap-aws-first-admin, req-tap-aws-access): a managed policy on the module's
# break-glass role. It grants a native Session Manager shell on this box,
# through this module's session document only, and read of the transcripts. Q68a (2026-12-03): only
# principals that could start a break-glass session may read those transcripts.
# break_glass = null (declared, never inferred) builds none of the four below.
data "aws_iam_policy_document" "break_glass" {
  count = local.break_glass ? 1 : 0
  statement {
    sid     = "StartBreakGlassShell"
    actions = ["ssm:StartSession"]
    resources = [
      aws_instance.box.arn,
      aws_ssm_document.break_glass_shell.arn,
    ]
    condition {
      test     = "BoolIfExists"
      variable = "ssm:SessionDocumentAccessCheck"
      values   = ["true"]
    }
  }
  statement {
    sid       = "EndOwnSessions"
    actions   = ["ssm:TerminateSession", "ssm:ResumeSession"]
    resources = ["arn:${local.partition}:ssm:*:*:session/$${aws:userid}-*"]
  }
  # Session Manager encrypts the break-glass session with the customer key: the principal starting it
  # needs GenerateDataKey on that key (code review, 2026-12-07; untested: x1 declares no break-glass).
  dynamic "statement" {
    for_each = local.customer_key == null ? [] : [1]
    content {
      sid       = "EncryptBreakGlassSession"
      actions   = ["kms:GenerateDataKey"]
      resources = [local.customer_key]
    }
  }
  statement {
    sid       = "ReadTranscripts"
    actions   = ["logs:GetLogEvents", "logs:FilterLogEvents", "logs:DescribeLogStreams"]
    resources = [aws_cloudwatch_log_group.sessions.arn, "${aws_cloudwatch_log_group.sessions.arn}:*"]
  }
}

resource "aws_iam_policy" "break_glass" {
  count       = local.break_glass ? 1 : 0
  name        = "${var.name_prefix}-break-glass"
  description = "TAP ${var.name_prefix}: break-glass shell on the box and read of its session transcripts"
  policy      = data.aws_iam_policy_document.break_glass[0].json
  tags        = local.tags
}

data "aws_iam_policy_document" "break_glass_assume" {
  count = local.break_glass ? 1 : 0
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = var.access.break_glass.trusted_principal_arns
    }
    dynamic "condition" {
      for_each = var.access.break_glass.require_mfa ? [1] : []
      content {
        test     = "Bool"
        variable = "aws:MultiFactorAuthPresent"
        values   = ["true"]
      }
    }
  }
}

resource "aws_iam_role" "break_glass" {
  count              = local.break_glass ? 1 : 0
  name               = "${var.name_prefix}-break-glass"
  description        = "TAP ${var.name_prefix}: break-glass shell; not for routine operation"
  assume_role_policy = data.aws_iam_policy_document.break_glass_assume[0].json
  tags               = local.tags
}

resource "aws_iam_role_policy_attachment" "break_glass" {
  count      = local.break_glass ? 1 : 0
  role       = aws_iam_role.break_glass[0].name
  policy_arn = aws_iam_policy.break_glass[0].arn
}
