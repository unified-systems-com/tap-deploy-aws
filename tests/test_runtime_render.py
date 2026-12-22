"""The production compose renders as ruled (Q86a, Q87, Q89b): the edge's settings, its hardening, and
the trusted proxy pinned to the edge's address (req-tap-aws-tls-6)."""

import json
import re
import sys
from pathlib import Path

import pytest

jinja2 = pytest.importorskip("jinja2")
yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from address_plan import plan  # noqa: E402

GROUP_VARS = yaml.safe_load((ROOT / "playbook/group_vars/all.yml").read_text())
DECL = json.loads((ROOT / "examples/declarations/valid.json").read_text())


def _render(**over):
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters["regex_replace"] = lambda s, a, b: re.sub(a, b, s)
    ctx = dict(GROUP_VARS)
    ctx.update(
        decl=DECL,
        tap_app_plan=plan(DECL["app_network"]["subnet"]),
        tap_alb_subnet_cidrs=["10.0.0.0/21", "10.0.8.0/21"],
        tap_record_id="x1",
        tap_deploy_src="/opt/tap-deploy/src",
        tap_box_region="us-gov-west-1",
    )
    ctx.update(over)
    src = (ROOT / "playbook/roles/stack/templates/compose.yml.j2").read_text()
    return yaml.safe_load(env.from_string(src).render(**ctx))


def test_the_edge_gets_every_required_setting():
    env = _render()["services"]["nginx"]["environment"]
    assert env["TAP_NGINX_SERVER_NAME"] == DECL["hostname"]
    assert env["TAP_NGINX_UPSTREAM"] == "172.30.255.3:8000"
    assert env["TAP_NGINX_TRUSTED_PROXY_CIDRS"] == "10.0.0.0/21,10.0.8.0/21"
    assert len([k for k in env if k.startswith("TAP_NGINX_")]) == 14
    assert env["TAP_NGINX_CLIENT_MAX_BODY_SIZE"] == "2621440" and env["TAP_NGINX_MAX_HEADERS"] == "100"


def test_the_timeout_chain_holds():
    s = GROUP_VARS["tap_nginx_settings"]
    secs = lambda v: int(v.rstrip("s"))  # noqa: E731
    alb_idle = int(re.search(r"idle_timeout\s*=\s*(\d+)", (ROOT / "modules/box/alb.tf").read_text()).group(1))
    assert 60 < secs(s["TAP_NGINX_UPSTREAM_READ_TIMEOUT"]) < alb_idle < secs(s["TAP_NGINX_KEEPALIVE_TIMEOUT"])


def test_the_edge_is_hardened():
    nginx = _render()["services"]["nginx"]
    assert nginx["read_only"] is True and nginx["cap_drop"] == ["ALL"]
    assert nginx["security_opt"] == ["no-new-privileges:true"]
    assert nginx["tmpfs"] == ["/run/tap-nginx:uid=101,gid=101,mode=0700,noexec,nosuid"]
    assert "logging" not in nginx
    assert nginx["ports"] == ["443:8443"]


def test_gunicorn_trusts_forwarded_headers_only_from_the_edge():
    web = _render()["services"]["web"]["environment"]
    assert web["TAP_TRUSTED_PROXY_IPS"] == "172.30.255.2/32"
    assert web["TAP_SECURE_PROXY_SSL_HEADER"] == "HTTP_X_FORWARDED_PROTO,https"
    assert "FORWARDED_ALLOW_IPS" not in web


def test_the_client_address_is_read_from_the_one_edge_entry():
    """tap-nginx sends one X-Forwarded-For entry ($remote_addr), so tap counts one proxy (tap#706)."""
    web = _render()["services"]["web"]["environment"]
    assert web["TAP_TRUSTED_PROXY_COUNT"] == "1"
    # The count is read only from the one address that may send the header: the edge's, alone.
    assert web["TAP_TRUSTED_PROXY_IPS"] == "172.30.255.2/32"


def test_the_edge_tmpfs_and_logs_are_deliberately_unbounded():
    nginx = _render()["services"]["nginx"]
    assert not any("size=" in m for m in nginx["tmpfs"])
    assert "max-size" not in json.dumps(nginx) and "max-file" not in json.dumps(nginx)
    src = (ROOT / "playbook/roles/stack/templates/compose.yml.j2").read_text()
    assert "Deliberately unbounded per aws-box Q90" in src and "tap#1648" in src
    assert not any(k.startswith("tap_nginx_log_") or k == "tap_nginx_run_tmpfs_size" for k in GROUP_VARS)


def test_web_is_the_staging_shape():
    c = _render()
    web = c["services"]["web"]
    assert "read_only" not in web
    assert web["entrypoint"] == ["/app/docker/entrypoint.sh"]
    vols = web["volumes"]
    assert vols[0] == "/var/lib/tap/src/tap:/app"
    assert "venv:/app/.venv" in vols and "uv_cache:/home/nonroot/.cache/uv" in vols
    assert set(c["volumes"]) == {"venv", "uv_cache"}
    assert web["tmpfs"] == ["/run/tap-gunicorn:size=4m,mode=1777", "/run/tap-queue:size=64k,mode=1777"]
    env = web["environment"]
    assert env["TAP_SECRET_SOURCE_DISTS"] == "--no-config --require-hashes -r /run/tap-secret-source/requirements.txt"
    assert "/etc/tap-box/share/secret-source:/run/tap-secret-source:ro" in vols
    assert env["DEBUG"] == "false" and env["TAP_SERVE_PROFILE"] == "production"


def test_postgres_stays_durable():
    db = _render()["services"]["db"]
    text = json.dumps(db)
    for flag in ("fsync", "synchronous_commit", "full_page_writes"):
        assert flag not in text


def test_postgres_starts_with_the_declared_limits():
    """The declared connection and lock limits reach tap-db's command line (George, 2026-12-06)."""
    decl = json.loads(json.dumps(DECL))
    decl["postgres"] = {"max_connections": 123, "max_locks_per_transaction": 777}
    command = _render(decl=decl)["services"]["db"]["command"]
    assert command[0] == "postgres"
    assert "max_connections=123" in command and "max_locks_per_transaction=777" in command


def test_containers_are_told_the_region_botocore_reads():
    """botocore reads AWS_DEFAULT_REGION, not AWS_REGION; containers have no IMDS to ask (x1, 2026-12-06)."""
    web = _render()["services"]["web"]["environment"]
    assert web["AWS_DEFAULT_REGION"] == "us-gov-west-1"


def test_the_creds_service_and_the_stage0_fetch_name_the_region_botocore_reads():
    unit = (ROOT / "playbook/roles/creds_endpoint/templates/tap-creds-endpoint.service.j2").read_text()
    assert "Environment=AWS_DEFAULT_REGION={{ tap_box_region }}" in unit
    fetch = (ROOT / "playbook/roles/boot_record/tasks/main.yml").read_text()
    assert "AWS_DEFAULT_REGION={{ tap_box_region }}" in fetch


def test_no_container_mounts_the_root_only_deploy_checkout():
    """The deploy checkout is root 0700; containers (uid 65532) read only the published share (x1, 2026-12-06)."""
    import re as _re

    texts = {
        "compose": (ROOT / "playbook/roles/stack/templates/compose.yml.j2").read_text(),
        "stack unit": (ROOT / "playbook/roles/stack/templates/tap-stack.service.j2").read_text(),
        "boot_record": (ROOT / "playbook/roles/boot_record/tasks/main.yml").read_text(),
    }
    for name, text in texts.items():
        bad = [m for m in _re.findall(r"\{\{ tap_deploy_src \}\}[^\s\"']*:/[^\s\"']*", text)]
        assert not bad, f"{name} mounts the deploy checkout into a container: {bad}"


def test_web_runs_with_the_group_the_ownership_model_gives_it():
    """The image's user has gid 65532; the box's directories are owned uid 65532 group 0 (x1, 2026-12-06)."""
    assert _render()["services"]["web"]["user"] == "65532:0"


def test_the_pointer_directory_is_emptied_in_place_never_removed():
    """A running web bind-mounts it; rm -rf and recreate left web on the deleted directory (x1, 2026-12-06)."""
    unit = (ROOT / "playbook/roles/stack/templates/tap-stack.service.j2").read_text()
    assert "rm -rf {{ tap_secret_pointers_dir }}" not in unit
    assert "find {{ tap_secret_pointers_dir }} -mindepth 1 -delete" in unit


def test_the_readiness_probe_host_is_allowed():
    """The health probe requests http://127.0.0.1:8000; Django must accept that Host (x1, 2026-12-06)."""
    web = _render()["services"]["web"]
    hosts = web["environment"]["ALLOWED_HOSTS"].split(",")
    assert "127.0.0.1" in hosts and hosts[0] != "127.0.0.1"
    assert not any(":" in p for p in web.get("ports", [])), "gunicorn's port must stay unpublished"



def test_every_manage_py_exec_in_web_uses_the_venv_python():
    """The image's `python` is the system Python without Django (x1, 2026-12-06)."""
    text = (ROOT / "playbook/roles/stack/tasks/main.yml").read_text()
    assert "web, python," not in text and "web python manage.py" not in text and "\n       python, manage.py" not in text
    assert text.count("tap_web_python") >= 5
    assert GROUP_VARS["tap_web_python"] == "/app/.venv/bin/python"


def test_web_sends_visitors_to_the_declared_login_page():
    web = _render()["services"]["web"]["environment"]
    assert web["TAP_LOGIN_URL"] == DECL["login_url"] == "/auth/oidc/okta/login/"


def test_every_stack_start_fires_and_confirms_stage_3():
    """A reboot must bring the scheduler and default workers back without a play (x1, 2026-12-07)."""
    unit = (ROOT / "playbook/roles/stack/templates/tap-stack.service.j2").read_text()
    post = unit[unit.index("ExecStartPost="):]  # one command, continued over several lines
    assert "queue_stage fire" in post
    assert "queue_stage confirm" in post



def test_the_unit_leaves_stage_3_to_a_running_play_and_bounds_its_confirm():
    """A play boots the record before stage 3; the unit must not fire first (code review, 2026-12-07)."""
    unit = (ROOT / "playbook/roles/stack/templates/tap-stack.service.j2").read_text()
    post = "\n".join(line for line in unit.splitlines() if not line.startswith("#"))
    assert "flock -n {{ tap_lock_file }} true || exit 0" in post
    assert "{{ tap_health_gate_seconds }}" in post


def test_a_public_alb_admits_only_the_declared_ingress():
    """Rules are additive: the in-VPC client ranges must not also apply to an internet-facing ALB (PR 4 review)."""
    net = (ROOT / "modules/box/network.tf").read_text()
    assert "for_each          = local.ingress_public ? toset([]) : toset(var.network.alb_client_cidrs)" in net
    assert "toset(local.ingress_public_cidrs)" in net


def test_the_alb_security_group_is_replaced_without_deadlock():
    """x1, 2026-12-07: destroy-then-create stalled on the box rule that referenced the old group."""
    net = (ROOT / "modules/box/network.tf").read_text()
    block = net[net.index('resource "aws_security_group" "alb"'):net.index('resource "aws_vpc_security_group_ingress_rule" "alb_https_in"')]
    assert "create_before_destroy = true" in block
    assert '"${var.name_prefix}-alb-public" : "${var.name_prefix}-alb"' in block


def test_a_public_zone_writes_validation_and_alias_records_and_refuses_an_internal_alb():
    """box.public_zone (2026-12-07): unattended certificate issuance and DNS, never for an internal ALB."""
    alb = (ROOT / "modules/box/alb.tf").read_text()
    assert 'resource "aws_route53_record" "acm_validation"' in alb
    assert "validation_record_fqdns = var.public_zone == null ? null" in alb
    assert 'resource "aws_route53_record" "public_hostname"' in alb
    assert "condition     = local.ingress_public" in alb
    assert "!data.aws_route53_zone.public[0].private_zone" in alb
    assert "allow_overwrite" not in alb.split('resource "aws_route53_record" "acm_validation"')[1].split("resource ")[0].replace("# No allow_overwrite", "")

