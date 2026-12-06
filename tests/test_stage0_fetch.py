"""Stage-0's fetch container (aws-box Q97a): the throwaway, hash-checked secret-source install, and
the container's argv and environment. Nothing reaches AWS: tap.boot_pointer is replaced by a stub that
reports what it was given and whether the provider is importable."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools/stage0_fetch.sh"
REQUIREMENTS = ROOT / "release/secret-source/requirements.txt"

STUB = '''
import importlib.metadata as md, json, sys
eps = [e.name for e in md.entry_points(group="tap.secret_sources")]
try:
    import aws_secrets_source  # noqa: F401
    importable = True
except ImportError:
    importable = False
print(json.dumps({"argv": sys.argv[1:], "provider_importable": importable, "entry_points": eps}))
'''


@pytest.fixture
def py314(tmp_path):
    if shutil.which("uv") is None:
        pytest.skip("uv not installed")
    venv = tmp_path / "image-venv"
    r = subprocess.run(["uv", "venv", "-q", "--python", "3.14", str(venv)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip(f"no Python 3.14 for uv: {r.stderr.strip()}")
    stub = tmp_path / "stubpath" / "tap"
    stub.mkdir(parents=True)
    (stub / "__init__.py").write_text("")
    (stub / "boot_pointer.py").write_text(STUB)
    return venv, tmp_path / "stubpath"


def _run(tmp_path, py314, requirements, *args):
    venv, stubpath = py314
    env = dict(os.environ)
    env.update(
        PATH=f"{venv / 'bin'}:{env['PATH']}",
        PYTHONPATH=str(stubpath),
        TAP_SECRET_SOURCE_REQUIREMENTS=str(requirements),
        TAP_SECRET_SOURCE_TARGET=str(tmp_path / "throwaway"),
        TAP_STAGE0_OUT=str(tmp_path / "out"),
    )
    env.pop("VIRTUAL_ENV", None)
    return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=env)


ARGS = ["https://github.com/o/r", "x1.boot.json", "0" * 40, "f" * 64]


def test_a_private_record_gets_the_provider_from_a_throwaway_hash_checked_install(tmp_path, py314):
    r = _run(tmp_path, py314, REQUIREMENTS, *ARGS, "boot_record")
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["provider_importable"] is True
    assert got["argv"][-2:] == ["--credential", "boot_record"]
    assert (tmp_path / "throwaway").is_dir()  # the target, never the image venv
    venv, _ = py314
    assert not list((venv / "lib").glob("python3.14/site-packages/aws_secrets_source*"))


def test_a_hash_mismatch_fails_the_fetch(tmp_path, py314):
    bad = tmp_path / "bad.txt"
    bad.write_text(REQUIREMENTS.read_text().replace("61394d34", "61394d35"))
    r = _run(tmp_path, py314, bad, *ARGS, "boot_record")
    assert r.returncode != 0
    assert "provider_importable" not in r.stdout


def test_a_public_record_installs_nothing(tmp_path, py314):
    r = _run(tmp_path, py314, REQUIREMENTS, *ARGS)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert "--credential" not in got["argv"] and not (tmp_path / "throwaway").exists()


def test_the_fetch_container_argv_and_env():
    jinja2 = pytest.importorskip("jinja2")
    yaml = pytest.importorskip("yaml")
    tasks = yaml.safe_load((ROOT / "playbook/roles/boot_record/tasks/main.yml").read_text())
    task = next(t for t in tasks if t["name"] == "Fetch the record with stage-0 inside the app image")
    ctx = dict(yaml.safe_load((ROOT / "playbook/group_vars/all.yml").read_text()))
    decl = json.loads((ROOT / "examples/declarations/valid.json").read_text())
    ctx.update(decl=decl, tap_deploy_src="/opt/tap-deploy/src", tap_box_region="us-gov-west-1")
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    argv = [env.from_string(str(a)).render(**ctx) for a in task["vars"]["tap_stage0_argv"]]
    assert argv[:3] == ["docker", "run", "--rm"]
    assert "--network=tap-app" in argv
    pairs = {argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-e"}
    assert "AWS_CONTAINER_CREDENTIALS_FULL_URI=http://169.254.170.2/tap/creds" in pairs
    assert "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE=/run/tap-creds/token" in pairs
    assert "TAP_SECRETS_ROOT=/run/tap-secrets" in pairs
    mounts = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-v"]
    data = [m for m in mounts if m.startswith("/var/lib/tap/")]
    assert data == ["/var/lib/tap/staging/boot:/stage/boot"]  # nothing else of the data volume
    assert "/run/tap-box/creds:/run/tap-creds:ro" in mounts
    assert "/etc/tap-box/share/secret-source:/run/tap-secret-source:ro" in mounts
    assert argv[argv.index("--tmpfs") + 1].startswith("/tmp")
    assert not any(re.search(r"169\\.254\\.169\\.254|--network=host", a) for a in argv)
    assert argv[-5:-4] == ["/usr/local/bin/tap-stage0-fetch"]
    assert argv[-4:] == [decl["boot_record"]["repo_url"], decl["boot_record"]["path"], decl["boot_record"]["commit"], decl["boot_record"]["sha256"]]


def test_the_fetch_tmpfs_allows_the_askpass_helper_to_run():
    """Docker's tmpfs is noexec by default; the git askpass helper lives on it (x1, 2026-12-06)."""
    yaml = pytest.importorskip("yaml")
    tasks = yaml.safe_load((ROOT / "playbook/roles/boot_record/tasks/main.yml").read_text())
    task = next(t for t in tasks if t["name"] == "Fetch the record with stage-0 inside the app image")
    argv = task["vars"]["tap_stage0_argv"]
    tmpfs = [argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"]
    assert tmpfs and all("exec" in t.split(":", 1)[1].split(",") for t in tmpfs if t.startswith("/tmp:")), tmpfs


def test_the_record_check_can_import_tap():
    """record_check.py imports tap.boot_records from the image's /app (x1, 2026-12-06: No module named 'tap')."""
    yaml = pytest.importorskip("yaml")
    tasks = yaml.safe_load((ROOT / "playbook/roles/boot_record/tasks/main.yml").read_text())
    task = next(t for t in tasks if t["name"].startswith("Verify the fetched record's canonical digest"))
    argv = task["ansible.builtin.command"]["argv"]
    assert "PYTHONPATH=/app" in argv
    unit = (ROOT / "playbook/roles/stack/templates/tap-stack.service.j2").read_text()
    check = next(line for line in unit.splitlines() if "record_check.py" in line)
    assert "-e PYTHONPATH=/app" in check

