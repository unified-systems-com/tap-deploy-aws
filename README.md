# tap-deploy-aws

TAP's single-box AWS deployment: one EC2 instance from a **stock Amazon Linux image**, provisioned by
Terraform and configured on the host by Ansible, driven by one CLI that CI calls. A second route, a
standalone AWS Marketplace appliance image, is specified and not yet built. Canon: [`specs/`](specs/) in this
repository since 2026-12-23 (requirement IDs `req-tap-aws-*`): the Terraform launch
([`spec-tap-deploy-aws.md`](specs/spec-tap-deploy-aws.md)), configuration on the host
([`spec-tap-deploy-aws-host.md`](specs/spec-tap-deploy-aws-host.md)) and the Marketplace launch
([`spec-tap-deploy-aws-marketplace.md`](specs/spec-tap-deploy-aws-marketplace.md)). Six requirements that
TAP's own code implements stay in tap, in
[`spec-tap-deploy-aws-core.md`](https://github.com/unified-systems-com/tap/blob/main/specs/spec-tap-deploy-aws-core.md).

Status: **phase 1 in progress** (tap#1472). Steps marked `PENDING tap#NNNN` depend on a core TAP change
that has not merged yet and refuse to run rather than skip silently.

## Layout

| Path | What it is |
| --- | --- |
| `modules/box` | The Terraform module: instance, data volume, plugin data volume, internal ALB + ACM, private zone record, security groups, instance profile, app secrets role, break-glass role, Secrets Manager entries and their write-only values, session transcript log group. Declares **no backend**. |
| `schema/declaration.schema.json` | The box declaration's JSON Schema. Every field required, none defaulted. |
| `playbook/` | The Ansible playbook: `first-boot.yml` (run locally by user-data) and `update-tap.yml` (pushed over the declared channel). |
| `cli/deploy` | The CLI: `plan`, `apply`, `update-tap` in this release; the spec's other operations are refused, naming when they arrive. |
| `tools/` | The declaration validator (CLI and box share it) and the boot record check run inside the app image. |
| `bootstrap/requirements.txt` | `ansible-core` and `jsonschema`, hash-locked, installed by user-data. |
| `examples/` | An example environment root and declaration. |

## Phase 1 is a staging box (aws-box Q96, 2026-12-04)

The box is a production server that can still be changed. Production-grade and unchanged: the
`tap-nginx` edge and its hardening, the pinned container addresses, the container-credentials service
with IMDS denied, SSM-only access, the internal ALB, Okta sign-in, durable Postgres, gunicorn with
`DEBUG` off. Changeable: TAP runs from a git checkout of public tap at `src/tap/` on the data volume
(cloned at the declared release's core tag), with the development stack's writable venv and uv cache
volumes, so people on the box can edit, restart, update packages, commit and push. GitHub credentials
and how local work is reconciled are the operator's. An update never discards local work: it stops,
names what it found, and changes nothing (`playbook/roles/checkout`).

## Rules this repository keeps

- **No secret value** in Terraform state, the plan, user-data, this repository or CI logs. The apply
  writes each Secrets Manager value through a write-only argument: Terraform generates some itself, and
  the rest arrive as an ephemeral input from the environment or the CI secret store. Their resource
  policy lets only the app secrets role read.
- **Explicit choices.** No variable or declaration field has a default.
- **Pinned inputs.** The deploy commit and the boot record are 40-hex commits (plus the record's sha256);
  images are named by digest.
- **User-data is inert after launch** (`ignore_changes = [user_data, ami]`): later changes reach the host
  only through a pushed play.

## The pipeline is a privileged host administrator

Once the pipeline's apply role holds a session on the box it can do anything there: Ansible needs root
and runs arbitrary modules, so no per-command allowlist on the host constrains it, and this repository
does not claim one. What protects that authority is around the session: OIDC federation with no stored
key, a protected environment with required reviewers, approval bound to every input, keys valid for 60
seconds, and one operation at a time (req-tap-aws-pipeline-8). Finer limits on automation use the
`teleport` channel and Teleport's RBAC.

## Break-glass and its transcripts (Q68a, ruled 2026-12-03)

Break-glass is a native Session Manager shell through the module's own session document, opened by
assuming the module's break-glass role (trusted only by the declared principals, with MFA when
declared). Session Manager records the transcript to the module's log group. The break-glass link
TAP mints there may appear in that transcript (accepted: it is single-use and redeemed at once).

Reading those transcripts is limited to principals who could start a break-glass session themselves:
the module grants transcript read to its break-glass role and to no other role it creates. This is an
IAM restriction, not a hard boundary: an account administrator can still read the log group. A
dedicated key for it was judged overkill (Q72, 2026-12-03).

## Upgrading the box

Before the box takes a new tap release, read that release's section of tap's
[docs/UPGRADING.md](https://github.com/unified-systems-com/tap/blob/main/docs/UPGRADING.md):
it lists the one-time steps an existing deployment must take (new required settings,
database volume resets), each with how to check it worked.

## Running the example

```sh
cd examples/sandbox
cp box.auto.tfvars.json.example box.auto.tfvars.json   # then fill in real ids
terraform init -backend=false && terraform validate
```

Real environments use `cli/deploy plan <env-dir> --backend-config <file>` from their own repository.
