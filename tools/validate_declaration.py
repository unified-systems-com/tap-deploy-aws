#!/usr/bin/env python3
"""Validate a TAP box declaration (req-tap-aws-declaration).

Used by the CLI before `plan` and by the box at every start and before every state-changing play,
so both sides apply one rule. Exit 0 when valid; otherwise exit 2 and print one line per problem,
naming the field. Needs `jsonschema` (hash-locked in bootstrap/requirements.txt).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Fields the first pass refuses, naming the issue each arrives with (req-tap-aws-declaration-7).
DEFERRED = {
    "logs": "Issue# 1521 - tap (structured logs leave the box)",
    "restore_test": "Issue# 1525 - tap (scheduled restore testing)",
    "egress": "Issue# 1528 - tap (per-plugin declared egress)",
}

# A backstop, not a proof (req-tap-aws-declaration-3): recognizable credential shapes.
CREDENTIAL_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ASIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{40,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
]


def problems(declaration: object, schema: dict) -> list[str]:
    import jsonschema

    out: list[str] = []
    if isinstance(declaration, dict):
        for field, issue in DEFERRED.items():
            if field in declaration:
                out.append(f"{field}: not accepted in this release; it arrives with {issue}")
    validator = jsonschema.Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(declaration), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(document)"
        if where in DEFERRED:
            continue
        out.append(f"{where}: {err.message}")
    app_network = declaration.get("app_network") if isinstance(declaration, dict) else None
    subnet = app_network.get("subnet") if isinstance(app_network, dict) else None
    if isinstance(subnet, str) and not any(p.startswith("app_network") for p in out):
        from address_plan import PlanError, plan  # noqa: PLC0415 (same directory)

        try:
            plan(subnet)
        except (PlanError, ValueError) as exc:
            out.append(f"app_network/subnet: {exc}")
    ingress = declaration.get("ingress") if isinstance(declaration, dict) else None
    if isinstance(ingress, list):
        import ipaddress  # noqa: PLC0415

        for cidr in ingress:
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                continue  # the schema names a malformed entry
            if str(net) != cidr:
                # Canonical form only: "203.0.113.7/24" and "203.0.113.0/24" are one AWS rule, and a duplicate
                # would fail at apply (AI review of tap-deploy-aws PR 4).
                out.append(f"ingress: {cidr!r} has host bits set; write the network as {str(net)!r}")
    registry = declaration.get("image_registry") if isinstance(declaration, dict) else None
    if isinstance(registry, dict) and registry.get("credential") is not None:
        # Refused, not ignored: no role logs in to a registry yet, so a declared credential would silently
        # have no effect (explicit over silent defaults; code review, 2026-12-07).
        out.append("image_registry/credential: a private-registry credential is not supported in this release; declare null")
    text = json.dumps(declaration)
    for pattern in CREDENTIAL_PATTERNS:
        if pattern.search(text):
            out.append(f"(document): holds a value shaped like a credential ({pattern.pattern}); the declaration names secrets, it never holds them")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: validate_declaration.py <schema.json> <declaration.json>", file=sys.stderr)
        return 64
    schema = json.loads(Path(argv[1]).read_text())
    try:
        declaration = json.loads(Path(argv[2]).read_text())
    except (OSError, ValueError) as exc:
        print(f"(document): cannot read the declaration: {exc}")
        return 2
    found = problems(declaration, schema)
    for line in found:
        print(line)
    return 2 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
