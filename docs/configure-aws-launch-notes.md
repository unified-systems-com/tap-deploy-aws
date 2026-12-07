# Notes toward the configure-aws-launch skill (tap-deploy-aws#1)

Collected while building phase 1; not the skill. The skill is written once X1 and X2 have run.

- The environment repository's root declares its backend; `deploy plan` refuses a root without one
  and needs `--backend-config <file>` (req-tap-aws-provision-3).
- `box.auto.tfvars.json` carries two keys: `declaration` (validated against
  `schema/declaration.schema.json`) and `box` (account facts: VPC, subnets, sizes, name prefix, tags,
  deploy commit). Start from `examples/sandbox/box.auto.tfvars.json.example`.
- ACM: with `tls.certificate.request = true` the apply waits on DNS validation. Create the records the
  `acm_validation_records` output prints in the public zone you control, during the apply.
- Register the IdP redirect URI the `idp_redirect_uris` output prints.
- Secrets are written by the apply, never typed into the console. `box.secret_writes` declares every
  entry in `declaration.secrets.entries` as `generate` (Terraform makes the value, for example the
  Django `secret-key`) or `input`. Each `input` entry's JSON object comes from the ephemeral
  `secret_values` variable, which you supply on every plan and apply from the environment, never from
  a tfvars file:

      export TF_VAR_secret_values='{"okta-client-secret": {"client_id": "...", "client_secret": "..."},
                                    "boot-repo-token": {"token": "..."}}'

  A value is written through `secret_string_wo`, so it is never in state or the plan. It is written
  when the entry is first created and again only when that entry's `version` is raised, which is how
  you rotate one. In CI the same variable comes from the CI system's secret store. Only the app
  secrets role can read the values back (resource policy).
- Break-glass: assume the `break_glass_role_arn` role, then
  `aws ssm start-session --target <instance> --document-name <break_glass_session_document>`.
  Only that role is granted read of the transcripts (Q68a). A staging box may declare `access.break_glass: null`
  (no break-glass role; the field is still required). Operators then use their own IAM credentials.
- Reaching the web UI in phase 1: SSM port forwarding, so no VPN, peering or public listener is needed.
  The internal ALB serves the ACM certificate for the declared hostname; forward a local port to it
  through the box, and point the hostname at loopback so the certificate and the IdP redirect URI match:
  `aws ssm start-session --target <instance> --document-name AWS-StartPortForwardingSessionToRemoteHost
  --parameters host=<alb_dns_name>,portNumber=443,localPortNumber=443`, plus a hosts-file line
  `127.0.0.1 <hostname>`, then browse `https://<hostname>/`. The forwarded connection reaches the ALB from
  the box, so `alb_client_cidrs` need only cover the box's subnet. A local port other than 443 works if
  the IdP redirect URI names that port too.
- Sizing (instance type, root, data and plugin data volumes) has no defaults; record the sizes chosen and why. Size the plugin data volume from the installed plugins' declared data needs.
