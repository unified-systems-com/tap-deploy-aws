output "instance_id" {
  description = "The box's instance id (the target the CLI pushes plays to)."
  value       = aws_instance.box.id
}

output "data_volume_id" {
  description = "The data volume's EBS id; the playbook mounts it by this id."
  value       = aws_ebs_volume.data.id
}

output "plugin_data_volume_id" {
  description = "The plugin data volume's EBS id."
  value       = aws_ebs_volume.plugin_data.id
}

output "alb_dns_name" {
  description = "The internal ALB's DNS name (the private zone aliases hostname to it)."
  value       = aws_lb.this.dns_name
}

output "idp_redirect_uris" {
  description = "The redirect URI to register at the IdP for each declared provider id (req-tap-aws-idp-2)."
  value       = { for id in var.idp_provider_ids : id => "https://${var.hostname}/auth/oidc/${id}/login/callback/" }
}

output "acm_validation_records" {
  description = "When the module requests the certificate: the DNS records to create in the customer's public zone."
  value = var.tls.certificate.request ? [
    for o in aws_acm_certificate.this[0].domain_validation_options : {
      name  = o.resource_record_name
      type  = o.resource_record_type
      value = o.resource_record_value
    }
  ] : []
}

output "app_secrets_role_arn" {
  description = "The role the container-credentials service hands the app containers."
  value       = aws_iam_role.app_secrets.arn
}

output "secret_arns" {
  description = "The empty Secrets Manager entries the operator fills, by name."
  value       = { for k, s in aws_secretsmanager_secret.entry : s.name => s.arn }
}

output "break_glass_role_arn" {
  description = "The break-glass role (Q68a: the only role the module grants transcript read)."
  value       = one(aws_iam_role.break_glass[*].arn) # null when break_glass is declared null
}

output "break_glass_session_document" {
  description = "The Session Manager document a break-glass shell must use (aws ssm start-session --document-name)."
  value       = aws_ssm_document.break_glass_shell.name
}

output "session_log_group" {
  description = "Where break-glass transcripts land."
  value       = aws_cloudwatch_log_group.sessions.name
}
