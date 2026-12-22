# Example root configuration: the shape an environment repository's root takes (req-tap-aws-repos).
# The real one lives in tap-sandbox-env and declares its own backend; this example declares none, so
# it is for `terraform validate` and a local read-only `plan` only.

terraform {
  required_version = ">= 1.11.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.0.0, < 7.0.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.7.0, < 4.0.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type = string
}

variable "declaration" {
  description = "The box declaration's fields, as the CLI renders them from tfvars (schema/declaration.schema.json)."
  type        = any
}

variable "secret_values" {
  description = "The \"input\" secret entries' JSON objects, keyed by entry name. Ephemeral: never in state, plan or tfvars; set TF_VAR_secret_values in the environment (or from the CI secret store)."
  type        = map(map(string))
  ephemeral   = true
  sensitive   = true
}

variable "box" {
  description = "Module inputs that are facts about the account rather than declaration fields."
  type        = any
}

module "box" {
  source = "../../modules/box"

  name_prefix                 = var.box.name_prefix
  tags                        = var.box.tags
  os                          = var.declaration.os
  instance_type               = var.box.instance_type
  root_volume                 = var.box.root_volume
  data_volume                 = var.box.data_volume
  plugin_data_volume          = var.box.plugin_data_volume
  network                     = var.box.network
  hostname                    = var.declaration.hostname
  ingress                     = var.declaration.ingress
  tls                         = var.declaration.tls
  private_zone                = var.box.private_zone
  public_zone                 = var.box.public_zone
  kms                         = var.declaration.kms
  imds                        = var.declaration.imds
  fips                        = var.declaration.fips
  access                      = var.declaration.access
  secrets                     = var.declaration.secrets
  secret_writes               = var.box.secret_writes
  secret_values               = var.secret_values
  idp_provider_ids            = var.box.idp_provider_ids
  session_log_retention_days  = var.box.session_log_retention_days
  secret_recovery_window_days = var.box.secret_recovery_window_days
  bootstrap = {
    deploy_repo_url  = var.box.deploy_repo_url
    deploy_commit    = var.box.deploy_commit
    declaration_json = jsonencode(var.declaration)
  }
}

output "box" {
  value = module.box
}
