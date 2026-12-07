"""The declaration validator's cases (req-tap-aws-declaration-2, -3, -7; req-tap-aws-repos-2; req-tap-aws-tls-1)."""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from validate_declaration import problems  # noqa: E402

SCHEMA = json.loads((ROOT / "schema" / "declaration.schema.json").read_text())
VALID = json.loads((ROOT / "examples" / "declarations" / "valid.json").read_text())


def _check(mutate):
    d = copy.deepcopy(VALID)
    mutate(d)
    return problems(d, SCHEMA)


def test_the_example_is_valid():
    assert problems(VALID, SCHEMA) == []


@pytest.mark.parametrize("field", SCHEMA["required"])
def test_each_required_field_is_named_when_missing(field):
    found = _check(lambda d: d.pop(field))
    assert any(f"'{field}' is a required property" in p for p in found)


@pytest.mark.parametrize("field", ["logs", "restore_test", "egress"])
def test_deferred_fields_name_their_issue(field):
    found = _check(lambda d: d.__setitem__(field, {}))
    assert any(p.startswith(f"{field}:") and "Issue# 15" in p for p in found)


def test_a_branch_in_place_of_a_commit_is_refused():
    found = _check(lambda d: d["boot_record"].__setitem__("commit", "main"))
    assert any(p.startswith("boot_record/commit") for p in found)


def test_an_image_by_tag_is_refused():
    found = _check(lambda d: d["release"]["images"].__setitem__("web", "ghcr.io/unified-systems-com/tap-web:latest"))
    assert any(p.startswith("release/images/web") for p in found)


def test_a_credential_shaped_value_is_refused():
    found = _check(lambda d: d["image_registry"].__setitem__("credential", "ghp_" + "a" * 36))
    assert any("shaped like a credential" in p for p in found)


def test_aws_managed_key_with_cross_account_copy_is_refused():
    found = _check(lambda d: d["backup"]["snapshots"].__setitem__("cross_account_copy", "123456789012"))
    assert any(p.startswith("backup/snapshots/cross_account_copy") for p in found)


def test_certificate_names_exactly_one_source():
    found = _check(lambda d: d["tls"]["certificate"].__setitem__("existing_arn", "arn:aws-us-gov:acm:us-gov-west-1:000000000000:certificate/x"))
    assert found


@pytest.mark.parametrize("path", ["/etc/x.boot.json", "../x.boot.json", "a/../x.boot.json", "x.json"])
def test_record_path_is_relative_and_a_boot_record(path):
    found = _check(lambda d: d["boot_record"].__setitem__("path", path))
    assert any(p.startswith("boot_record/path") for p in found)


@pytest.mark.parametrize("path", ["x1.boot.json", "records/x1.boot.json"])
def test_record_path_accepts_relative_paths(path):
    assert _check(lambda d: d["boot_record"].__setitem__("path", path)) == []


@pytest.mark.parametrize("subnet", ["8.8.8.0/28", "172.30.255.0/30", "172.30.255.0", "not-a-cidr"])
def test_app_network_subnet_is_a_private_ipv4_cidr(subnet):
    found = _check(lambda d: d["app_network"].__setitem__("subnet", subnet))
    assert any(p.startswith("app_network/subnet") for p in found)


def test_a_subnet_too_small_for_the_address_plan_names_the_shortfall():
    found = _check(lambda d: d["app_network"].__setitem__("subnet", "172.30.255.0/29"))
    assert any(p.startswith("app_network/subnet") and "8 short" in p for p in found)


@pytest.mark.parametrize("commit", [None, "v0.6.4", "85577c0", "Z" * 40])
def test_core_commit_is_a_required_40_hex_commit(commit):
    def mutate(d):
        if commit is None:
            d["release"].pop("core_commit")
        else:
            d["release"]["core_commit"] = commit
    found = _check(mutate)
    assert any(p.startswith("release") and "core_commit" in p for p in found)


def test_break_glass_declared_null_is_valid():
    assert _check(lambda d: d["access"].__setitem__("break_glass", None)) == []


def test_break_glass_left_out_is_refused_not_read_as_none():
    found = _check(lambda d: d["access"].pop("break_glass"))
    assert found and any("break_glass" in p for p in found)


def test_break_glass_with_no_principal_is_refused():
    found = _check(lambda d: d["access"]["break_glass"].__setitem__("trusted_principal_arns", []))
    assert found


@pytest.mark.parametrize("field", ["max_connections", "max_locks_per_transaction"])
def test_postgres_limits_are_required_with_no_default(field):
    found = _check(lambda d: d["postgres"].pop(field))
    assert any("postgres" in p for p in found), found
    assert _check(lambda d: d.pop("postgres")), "a declaration without postgres must be refused"


def test_login_url_is_required_and_a_path():
    assert _check(lambda d: d.pop("login_url")), "a declaration without login_url must be refused"
    assert _check(lambda d: d.__setitem__("login_url", "https://evil.example/")), "a full URL is refused"
    # Scheme-relative: a browser reads "//evil.example/" as another host (AI review of tap PR 1819).
    assert _check(lambda d: d.__setitem__("login_url", "//evil.example/")), "a scheme-relative URL is refused"
    assert _check(lambda d: d.__setitem__("login_url", "/a//b/")), "an empty segment is refused"
    assert _check(lambda d: d.__setitem__("login_url", "/")), "the root would loop the login wall onto itself"
    assert not _check(lambda d: d.__setitem__("login_url", "/auth/passkey/login/"))



def test_null_objects_are_reported_not_crashed_on():
    assert _check(lambda d: d.__setitem__("app_network", None))


def test_a_registry_credential_is_refused_until_supported():
    assert _check(lambda d: d["image_registry"].__setitem__("credential", "tap-x/registry-token"))


def test_ingress_is_required_and_never_open_by_omission():
    """aws-box Q138b: "internal", a non-empty CIDR list, or "any"; never inferred from absence."""
    assert _check(lambda d: d.pop("ingress")), "a missing ingress must be refused"
    assert _check(lambda d: d.__setitem__("ingress", [])), "an empty list must be refused"
    assert _check(lambda d: d.__setitem__("ingress", ["0.0.0.0/0"])), "open-to-all must be written as any"
    assert _check(lambda d: d.__setitem__("ingress", ["10.1.2.3/0"])), "a /0 in any spelling is refused"
    assert _check(lambda d: d.__setitem__("ingress", ["203.0.113.7/24"])), "host bits set: write the network"
    assert _check(lambda d: d.__setitem__("ingress", ["99.123.5.224"])), "a bare address is not a CIDR"
    assert _check(lambda d: d.__setitem__("ingress", "*")), "only the words internal and any"
    for ok in ("internal", "any", ["99.123.5.224/32"], ["10.0.0.0/8", "203.0.113.7/32"]):
        assert not _check(lambda d, v=ok: d.__setitem__("ingress", v)), ok

