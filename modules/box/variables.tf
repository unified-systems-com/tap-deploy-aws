# Every variable here is a field of the box declaration (req-tap-aws-declaration) or a fact about
# the network the box lands in. None has a default: a choice is declared or the plan is refused
# (explicit over silent defaults). The CLI validates the same fields against
# schema/declaration.schema.json before `plan`.

variable "name_prefix" {
  description = "Prefix for every resource name this module creates (for example tap-ami-x1). One installation per prefix."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,27}$", var.name_prefix))
    error_message = "name_prefix must be 3-28 characters (the load balancer and target group names append 4 and AWS caps them at 32) of lowercase letters, digits and hyphens, starting with a letter."
  }
}

variable "tags" {
  description = "Tags applied to every resource (the installation tag is added by the module)."
  type        = map(string)
}

variable "os" {
  description = "Amazon Linux release: al2027 or al2023 (req-tap-aws-shape)."
  type = object({
    release      = string
    architecture = string
  })
  validation {
    condition     = contains(["al2027", "al2023"], var.os.release) && contains(["x86_64", "arm64"], var.os.architecture)
    error_message = "os.release must be al2027 or al2023, and os.architecture x86_64 or arm64."
  }
}

variable "instance_type" {
  description = "EC2 instance type (req-tap-aws-sizing). A required launch setting; there is no default size. Its architecture must match os.architecture."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]*\\.[a-z0-9]+$", var.instance_type))
    error_message = "instance_type must be an EC2 instance type such as t4g.medium (set it; there is no default)."
  }
}

variable "root_volume" {
  description = "Root volume: OS, engine and image store only (req-tap-aws-shape). A required launch setting; no default size."
  type = object({
    size_gib = number
    type     = string
  })
  validation {
    condition     = var.root_volume.size_gib != null && var.root_volume.size_gib >= 1
    error_message = "root_volume.size_gib must be set (there is no default)."
  }
}

variable "data_volume" {
  description = "The data volume that holds the whole installation (req-tap-aws-data-volume). iops and throughput apply to gp3/io* types only; set them to null otherwise."
  type = object({
    size_gib   = number
    type       = string
    iops       = number
    throughput = number
  })
  validation {
    condition     = var.data_volume.size_gib != null && var.data_volume.size_gib >= 1
    error_message = "data_volume.size_gib must be set (there is no default); iops and throughput are set explicitly, null where the type has none."
  }
}

variable "plugin_data_volume" {
  description = "The plugin data volume, mounted at /var/lib/tap/plugin-data (TAP_PLUGIN_DATA_ROOT), separate from the data volume so a plugin's corpus can neither fill nor be sized by the installation's own state (aws-box ruling 2026-12-06). Same shape and rules as data_volume."
  type = object({
    size_gib   = number
    type       = string
    iops       = number
    throughput = number
  })
  validation {
    condition     = var.plugin_data_volume.size_gib != null && var.plugin_data_volume.size_gib >= 1
    error_message = "plugin_data_volume.size_gib must be set (there is no default): size it from the installed plugins' declared data needs; iops and throughput are set explicitly, null where the type has none."
  }
}

variable "network" {
  description = "Where the box and its ALB land. The box subnet is private (no public address); the ALB needs two subnets in different AZs."
  type = object({
    vpc_id           = string
    box_subnet_id    = string
    alb_subnet_ids   = list(string)
    alb_client_cidrs = list(string)
  })
  validation {
    condition     = length(var.network.alb_subnet_ids) >= 2
    error_message = "network.alb_subnet_ids needs at least two subnets (an ALB spans two AZs)."
  }
}

variable "ingress" {
  description = "Who may reach the HTTPS front door (declaration.ingress, aws-box Q138b): \"internal\", a non-empty list of canonical IPv4 CIDRs, or \"any\". No default. Switching an existing box between internal and public replaces its ALB (AWS cannot change a scheme in place): the front door is down for the replacement and the ALB's DNS name changes, so the public CNAME must be updated; schedule it."
  type        = any
  validation {
    condition = (
      var.ingress == "internal" || var.ingress == "any" ||
      (can(tolist(var.ingress)) && length(try(tolist(var.ingress), [])) > 0 &&
        alltrue([for c in try(tolist(var.ingress), []) : can(cidrhost(c, 0)) && try(tonumber(split("/", c)[1]), 0) > 0 && !strcontains(c, ":") &&
      try("${cidrhost(c, 0)}/${split("/", c)[1]}" == c, false)]))
    )
    error_message = "ingress must be \"internal\", \"any\", or a non-empty list of canonical IPv4 CIDRs (no host bits set) with no /0 in any spelling (write \"any\" for open-to-all)."
  }
}

variable "hostname" {
  description = "The hostname users reach; it also fixes the passkey relying-party ID (req-tap-aws-tls)."
  type        = string
  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.hostname))
    error_message = "hostname must be a lowercase DNS name."
  }
}

variable "tls" {
  description = <<-EOT
    TLS mode (req-tap-aws-tls). The first pass supports external-terminator with
    terminator=terraform-alb and backend=tls-self-issued only; certificate names exactly one source:
    an existing ACM certificate ARN, or a request for a new DNS-validated public certificate.
  EOT
  type = object({
    mode       = string
    terminator = string
    backend    = string
    certificate = object({
      existing_arn = string
      request      = bool
    })
  })
  validation {
    condition     = var.tls.mode == "external-terminator" && var.tls.terminator == "terraform-alb" && var.tls.backend == "tls-self-issued"
    error_message = "The first pass supports only tls.mode=external-terminator, tls.terminator=terraform-alb, tls.backend=tls-self-issued (req-tap-aws-tls-8)."
  }
  validation {
    condition     = (var.tls.certificate.existing_arn != null) != var.tls.certificate.request
    error_message = "tls.certificate must name exactly one source: existing_arn, or request = true."
  }
}

variable "private_zone" {
  description = "The Route 53 private hosted zone that resolves hostname to the ALB inside the VPC: create one, or name an existing zone id."
  type = object({
    create           = bool
    existing_zone_id = string
  })
  validation {
    condition     = var.private_zone.create != (var.private_zone.existing_zone_id != null)
    error_message = "private_zone must set exactly one of create = true or existing_zone_id."
  }
}

variable "public_zone" {
  description = "The Route 53 public hosted zone the module writes this box's public records into (aws-box, 2026-12-07): null leaves them to the operator (the acm_validation_records output and a CNAME to alb_dns_name), or { zone_id } has the module write the certificate's DNS validation records and the hostname's alias to the ALB, so a launch needs no manual DNS step. Required, no default. A zone requires a public ALB (ingress not \"internal\") and a hostname inside the zone."
  type = object({
    zone_id = string
  })
}

variable "kms" {
  description = "Which key encrypts the box's data (req-tap-aws-kms): aws-managed, or customer with the key's ARN."
  type = object({
    mode    = string
    key_arn = string
  })
  validation {
    condition = (
      (var.kms.mode == "aws-managed" && var.kms.key_arn == null) ||
      (var.kms.mode == "customer" && var.kms.key_arn != null)
    )
    error_message = "kms.mode must be aws-managed (no key_arn) or customer (with key_arn)."
  }
}

variable "imds" {
  description = "Whether containers may reach the instance metadata service (req-tap-aws-imds): denied (hop limit 1) or allowed (hop limit 2)."
  type = object({
    containers = string
  })
  validation {
    condition     = contains(["denied", "allowed"], var.imds.containers)
    error_message = "imds.containers must be denied or allowed."
  }
}

variable "fips" {
  description = "Whether the host runs in FIPS mode and the ALB uses a FIPS TLS policy (req-tap-aws-fips)."
  type        = bool
}

variable "access" {
  description = <<-EOT
    Declared access channels (req-tap-aws-access). The first pass builds ssm only.
    break_glass: the module creates a break-glass role, assumable only by trusted_principal_arns (with
    MFA when require_mfa), which may open a native Session Manager shell on the box. It is the only role
    the module grants read of the session transcripts (Q68a, 2026-12-03). null declares no break-glass
    role (staging, ruled 2026-12-05): the field is still required, so its absence is never read as "none".
  EOT
  type = object({
    channels = list(string)
    break_glass = object({
      trusted_principal_arns = list(string)
      require_mfa            = bool
    }) # nullable: null declares no break-glass role
  })
  validation {
    condition     = length(var.access.channels) >= 1 && alltrue([for c in var.access.channels : contains(["ssm", "ssh", "teleport"], c)])
    error_message = "access.channels needs at least one of ssm, ssh, teleport."
  }
  validation {
    condition     = alltrue([for c in var.access.channels : c == "ssm"])
    error_message = "The first pass builds the ssm channel only; ssh and teleport are not yet implemented in this module."
  }
  validation {
    condition     = var.access.break_glass == null ? true : length(var.access.break_glass.trusted_principal_arns) >= 1
    error_message = "access.break_glass.trusted_principal_arns needs at least one principal (or declare break_glass as null for no break-glass role)."
  }
}

variable "secrets" {
  description = <<-EOT
    Secrets Manager (req-tap-aws-secrets). prefix: every secret_id the record names must sit under it
    (for example tap/x1/). entries: names (relative to prefix) the module creates. secret_writes says
    how each one gets its value; the value is written through a write-only argument and is never in
    state or the plan.
  EOT
  type = object({
    prefix  = string
    entries = list(string)
  })
  validation {
    condition     = can(regex("^[A-Za-z0-9/_+=.@-]+/$", var.secrets.prefix))
    error_message = "secrets.prefix must be a Secrets Manager name prefix ending in /."
  }
}

variable "bootstrap" {
  description = <<-EOT
    What user-data hands the first-boot play (req-tap-aws-host-config-1): the deploy repository's URL and
    a 40-hex commit, and the rendered declaration (non-secret JSON). User-data is read once at launch;
    changing these later is inert (ignore_changes) and reaches the host only through a pushed play.
  EOT
  type = object({
    deploy_repo_url  = string
    deploy_commit    = string
    declaration_json = string
  })
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.bootstrap.deploy_commit))
    error_message = "bootstrap.deploy_commit must be a 40-hex commit; a branch or tag is refused."
  }
  validation {
    condition     = startswith(var.bootstrap.deploy_repo_url, "https://")
    error_message = "bootstrap.deploy_repo_url must be an https:// git URL."
  }
}

variable "secret_recovery_window_days" {
  description = "Secrets Manager recovery window for the module's entries, in days (7-30). Declared; there is no default window."
  type        = number
  validation {
    condition     = var.secret_recovery_window_days >= 7 && var.secret_recovery_window_days <= 30
    error_message = "secret_recovery_window_days must be between 7 and 30 (Secrets Manager's range)."
  }
}

variable "session_log_retention_days" {
  description = "Retention of the Session Manager transcript log group, in days. Declared; there is no default retention."
  type        = number
}

variable "idp_provider_ids" {
  description = "The boot record's openid_connect provider ids; the module outputs the redirect URI to register for each (req-tap-aws-idp-2). An empty list is a declaration of no IdP."
  type        = list(string)
}


variable "secret_writes" {
  description = <<-EOT
    How each Secrets Manager entry gets its value, keyed by entry name; every entry in secrets.entries
    is declared here, and nothing else is. source "generate": Terraform generates the value (an
    ephemeral random_password of `length`) and stores it as {"<field>": value}. source "input": the
    value is the entry's JSON object from the ephemeral secret_values input. Either way it is written
    through secret_string_wo, so it is never in state or the plan. version: the write version; the
    value is written when the entry is first created and again only when version is raised
    (rotation). Raising a generated entry's version replaces its value.
  EOT
  type = map(object({
    source  = string
    version = number
    field   = optional(string)
    length  = optional(number)
  }))
  validation {
    condition     = alltrue([for w in values(var.secret_writes) : contains(["generate", "input"], w.source)])
    error_message = "secret_writes: each source is \"generate\" or \"input\"."
  }
  validation {
    condition = alltrue([for w in values(var.secret_writes) :
      w.source == "input" ? (w.field == null && w.length == null) : (w.field != null && w.length != null && w.length >= 32)
    ])
    error_message = "secret_writes: a \"generate\" entry sets field and a length of at least 32; an \"input\" entry sets neither."
  }
  validation {
    condition     = alltrue([for w in values(var.secret_writes) : w.version >= 1 && floor(w.version) == w.version])
    error_message = "secret_writes: each version is a whole number, starting at 1."
  }
}

variable "secret_values" {
  description = <<-EOT
    The values of the "input" entries, keyed by entry name, each the JSON object TAP reads for that
    entry (for example {"client_id": ..., "client_secret": ...}). Ephemeral: Terraform never stores it
    in state or the plan. Supply it on every plan and apply, from the environment (TF_VAR_secret_values)
    or the CI system's secret store; never in a tfvars file.
  EOT
  type        = map(map(string))
  ephemeral   = true
  sensitive   = true
  nullable    = false
}
