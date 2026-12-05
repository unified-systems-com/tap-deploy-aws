# req-tap-aws-provision: Terraform never writes a secret value. Each declared entry is created EMPTY;
# the operator puts the value in through the console or CLI. The resource policy lets nothing but the
# app secrets role read the value.

resource "aws_secretsmanager_secret" "entry" {
  for_each    = toset(var.secrets.entries)
  name        = "${var.secrets.prefix}${each.value}"
  description = "TAP ${var.name_prefix}: filled by the operator; read only by the app secrets role"
  kms_key_id  = local.customer_key
  tags        = local.tags

  recovery_window_in_days = var.secret_recovery_window_days
}

data "aws_iam_policy_document" "entry" {
  for_each = toset(var.secrets.entries)
  statement {
    sid       = "OnlyTheAppSecretsRoleReads"
    effect    = "Deny"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = ["*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.app_secrets.arn]
    }
  }
}

resource "aws_secretsmanager_secret_policy" "entry" {
  for_each   = toset(var.secrets.entries)
  secret_arn = aws_secretsmanager_secret.entry[each.value].arn
  policy     = data.aws_iam_policy_document.entry[each.value].json
}

# Break-glass session transcripts (req-tap-aws-access-4).
resource "aws_cloudwatch_log_group" "sessions" {
  name              = "/tap/${var.name_prefix}/session-manager"
  retention_in_days = var.session_log_retention_days
  kms_key_id        = local.customer_key
  tags              = local.tags
}

# The native shell break-glass uses. Session Manager streams its transcript to the log group; with a
# customer key the session data is also KMS-encrypted (Session Manager accepts only a customer key).
resource "aws_ssm_document" "break_glass_shell" {
  name            = "${var.name_prefix}-break-glass-shell"
  document_type   = "Session"
  document_format = "JSON"
  tags            = local.tags

  content = jsonencode({
    schemaVersion = "1.0"
    description   = "TAP ${var.name_prefix}: break-glass native shell, transcript to CloudWatch Logs"
    sessionType   = "Standard_Stream"
    inputs = {
      s3BucketName                = ""
      s3KeyPrefix                 = ""
      s3EncryptionEnabled         = false
      cloudWatchLogGroupName      = aws_cloudwatch_log_group.sessions.name
      cloudWatchEncryptionEnabled = local.customer_key != null
      cloudWatchStreamingEnabled  = true
      kmsKeyId                    = local.customer_key == null ? "" : local.customer_key
      runAsEnabled                = false
      runAsDefaultUser            = ""
      idleSessionTimeout          = ""
      maxSessionDuration          = ""
      shellProfile = {
        linux   = ""
        windows = ""
      }
    }
  })
}
