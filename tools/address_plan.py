#!/usr/bin/env python3
"""The app network's address plan (Q87, 2026-12-04), derived from the declared subnet in ONE place.

The lower half of `app_network.subnet` holds fixed addresses at fixed offsets: the gateway (the
container-credentials service listens there) and one per long-running service. The upper half is
Docker's `--ip-range`, so one-off containers (the record fetch, the secrets_source install, the
creds probe, any `docker compose run`) only ever get dynamic addresses and can never take a pinned
one. Nothing on the box picks addresses dynamically for a long-running service.

Used by the declaration validator (refuse a subnet too small for the plan) and by the playbook
(`python address_plan.py <subnet>` prints the plan as JSON). Stdlib only.
"""

from __future__ import annotations

import ipaddress
import json
import sys

# Offsets from the subnet's network address. Add a long-running service here, and nowhere else.
FIXED_OFFSETS: dict[str, int] = {
    "gateway": 1,
    "nginx": 2,
    "web": 3,
    "db": 4,
}


class PlanError(ValueError):
    pass


def plan(subnet: str) -> dict[str, object]:
    net = ipaddress.ip_network(subnet, strict=True)
    if net.version != 4:
        raise PlanError(f"app_network.subnet {subnet} is not IPv4")
    half = net.num_addresses // 2
    highest = max(FIXED_OFFSETS.values())
    # The fixed half must hold every offset; the dynamic half is the whole upper half.
    if highest >= half:
        need = 2 * (1 << highest.bit_length())  # halves are powers of two
        prefix = 32 - (need.bit_length() - 1)
        raise PlanError(
            f"app_network.subnet {subnet} has {net.num_addresses} addresses; the address plan needs a fixed lower "
            f"half holding offsets up to {highest} and an equal dynamic upper half ({need} addresses, /{prefix} "
            f"or larger), so it is {need - net.num_addresses} short"
        )
    upper = list(net.subnets(prefixlen_diff=1))[1]
    return {
        "subnet": str(net),
        "gateway": str(net.network_address + FIXED_OFFSETS["gateway"]),
        "fixed": {name: str(net.network_address + off) for name, off in FIXED_OFFSETS.items() if name != "gateway"},
        "ip_range": str(upper),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: address_plan.py <subnet>", file=sys.stderr)
        return 64
    try:
        print(json.dumps(plan(argv[1])))
    except (PlanError, ValueError) as exc:
        print(f"app_network: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
