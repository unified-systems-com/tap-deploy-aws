# req-tap-aws-provision: no secret value is ever in Terraform state or the plan. Each declared entry is
# created, then given its value through a write-only argument (secret_string_wo), which Terraform sends
# to AWS during the apply and does not keep (aws-box Q123, 2026-12-06). The resource policy lets
# nothing but the app secrets role read the value.

resource "aws_secretsmanager_secret" "entry" {
  for_each    = toset(var.secrets.entries)
  name        = "${var.secrets.prefix}${each.value}"
  description = "TAP ${var.name_prefix}: written write-only by the apply; read only by the app secrets role"
  kms_key_id  = local.customer_key
  tags        = local.tags

  recovery_window_in_days = var.secret_recovery_window_days

  # A precondition, not a `check` block: a check only warns, and the plan must FAIL (code review,
  # 2026-12-07). Every entry is filled, and no write is aimed at an undeclared entry.
  lifecycle {
    precondition {
      condition     = toset(keys(var.secret_writes)) == toset(var.secrets.entries)
      error_message = "secret_writes must declare exactly the entries in secrets.entries."
    }
  }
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

# Every entry is declared in secret_writes, and secret_writes names only declared entries: an entry
# nobody fills, or a write aimed at nothing, is refused at plan rather than discovered at first boot.
locals {
  secret_writes_generate = { for k, w in var.secret_writes : k => w if w.source == "generate" }
  secret_writes_input    = { for k, w in var.secret_writes : k => w if w.source == "input" }
}

ephemeral "random_password" "generated" {
  for_each = local.secret_writes_generate
  length   = each.value.length
}

resource "aws_secretsmanager_secret_version" "generated" {
  for_each                 = local.secret_writes_generate
  secret_id                = aws_secretsmanager_secret.entry[each.key].id
  secret_string_wo         = jsonencode({ (each.value.field) = ephemeral.random_password.generated[each.key].result })
  secret_string_wo_version = each.value.version
}

resource "aws_secretsmanager_secret_version" "input" {
  for_each                 = local.secret_writes_input
  secret_id                = aws_secretsmanager_secret.entry[each.key].id
  secret_string_wo         = jsonencode(var.secret_values[each.key])
  secret_string_wo_version = each.value.version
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
