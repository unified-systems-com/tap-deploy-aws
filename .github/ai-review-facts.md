# Facts for reviewers: tap-deploy-aws

- This repository is TAP's single-box AWS deployment: a Terraform module (`modules/box`), an Ansible
  playbook (`playbook/`), a stdlib-only Python CLI (`cli/deploy`), and the box declaration's JSON
  Schema (`schema/`). Its canon is `specs/` in this repository (since 2026-12-23): the Terraform launch,
  the host configuration and the Marketplace appliance. Six requirements TAP's own code implements
  stay in unified-systems-com/tap's `specs/spec-tap-deploy-aws-core.md`. Requirement IDs are
  `req-tap-aws-*`.
- Rules that apply to every change: no secret value in Terraform state, user-data, the repository or
  CI logs; every choice is a required declaration with no default; images by digest only; boot
  record and deploy commit pinned by 40-hex commit plus sha256; the module declares no backend.
- Steps marked `PENDING tap#NNNN` depend on a core TAP change that has not merged; they are written
  against the spec and are expected to change.
