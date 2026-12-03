# The module declares NO backend (req-tap-aws-provision-3): the environment repository's root
# configuration declares its own, and the CLI passes its settings through -backend-config.
terraform {
  required_version = ">= 1.11.0" # write-only arguments (secret_string_wo) need 1.11

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.0.0, < 7.0.0"
    }
  }
}
