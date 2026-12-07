"""The app network's address plan (Q87): fixed offsets in the lower half, ip-range = upper half."""

import ipaddress
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from address_plan import FIXED_OFFSETS, PlanError, plan  # noqa: E402


def test_the_plan_for_the_example_subnet():
    assert plan("172.30.255.0/28") == {
        "subnet": "172.30.255.0/28",
        "gateway": "172.30.255.1",
        "fixed": {"nginx": "172.30.255.2", "web": "172.30.255.3", "db": "172.30.255.4"},
        "ip_range": "172.30.255.8/29",
    }


@pytest.mark.parametrize("subnet", ["172.30.255.0/28", "10.20.0.0/24", "192.168.4.0/26"])
def test_fixed_addresses_sit_in_the_lower_half_and_the_range_is_the_upper_half(subnet):
    net = ipaddress.ip_network(subnet)
    lower, upper = net.subnets(prefixlen_diff=1)
    p = plan(subnet)
    assert p["ip_range"] == str(upper)
    for addr in [p["gateway"], *p["fixed"].values()]:
        assert ipaddress.ip_address(addr) in lower
    offsets = {name: int(ipaddress.ip_address(a)) - int(net.network_address) for name, a in p["fixed"].items()}
    assert offsets == {k: v for k, v in FIXED_OFFSETS.items() if k != "gateway"}
    assert len(set(p["fixed"].values()) | {p["gateway"]}) == len(FIXED_OFFSETS)


@pytest.mark.parametrize(("subnet", "short"), [("172.30.255.0/29", 8), ("172.30.255.0/30", 12)])
def test_a_subnet_too_small_is_refused_naming_the_shortfall(subnet, short):
    with pytest.raises(PlanError, match=f"{short} short"):
        plan(subnet)


def test_every_long_running_compose_service_has_an_offset():
    import re

    template = (Path(__file__).resolve().parent.parent / "playbook/roles/stack/templates/compose.yml.j2").read_text()
    services = re.findall(r"^  ([a-z]+):\n", template.split("\nservices:\n", 1)[1].split("\nnetworks:\n", 1)[0], re.M)
    assert services and set(services) <= set(FIXED_OFFSETS)
    for svc in services:
        assert f"tap_app_plan.fixed.{svc}" in template
