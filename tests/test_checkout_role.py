"""The checkout role (req-tap-aws-runtime-10, req-tap-aws-app-update-15/-16), run for real with
ansible-playbook against a local git repository standing in for tap. Skipped where ansible-playbook
is not installed."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def upstream(tmp_path):
    repo = tmp_path / "tap.git-src"
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    git("config", "user.email", "t@example.invalid", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    for tag in ("v0.6.4", "v0.6.5"):
        (repo / "VERSION").write_text(tag + "\n")
        git("add", "VERSION", cwd=repo)
        git("commit", "-q", "-m", tag, cwd=repo)
        git("tag", tag, cwd=repo)
    return repo


def run_role(tmp_path, upstream, tag):
    playbook = tmp_path / "p.yml"
    playbook.write_text(
        f"""- hosts: localhost
  gather_facts: false
  vars:
    tap_core_repo_url: "file://{upstream}"
    tap_src_dir: "{tmp_path / 'src' / 'tap'}"
    tap_checkout_box_paths: ["/boot/*.boot.json", "/logs/"]
    decl: {{release: {{core_tag: "{tag}"}}}}
  roles:
    - role: {ROOT / 'playbook/roles/checkout'}
"""
    )
    return subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", str(playbook)],
        capture_output=True, text=True,
    )


def tree_digest(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if ".git" in p.relative_to(path).parts:
            continue
        h.update(str(p.relative_to(path)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def test_first_boot_clones_at_the_tag_and_a_clean_update_moves(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    assert git("rev-parse", "HEAD", cwd=src) == git("rev-parse", "v0.6.4^{commit}", cwd=upstream)
    assert run_role(tmp_path, upstream, "v0.6.5").returncode == 0
    assert (src / "VERSION").read_text() == "v0.6.5\n"


@pytest.mark.parametrize("kind", ["uncommitted", "untracked", "local-commit"])
def test_local_work_stops_the_update_and_leaves_the_checkout_as_it_was(tmp_path, upstream, kind):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    if kind == "uncommitted":
        (src / "VERSION").write_text("edited on the box\n")
    elif kind == "untracked":
        (src / "notes.txt").write_text("mine\n")
    else:
        git("-c", "user.email=b@example.invalid", "-c", "user.name=b", "commit", "-q", "--allow-empty", "-m", "box fix", cwd=src)
    before, head = tree_digest(src), git("rev-parse", "HEAD", cwd=src)
    result = run_role(tmp_path, upstream, "v0.6.5")
    assert result.returncode != 0
    assert "holds local work" in result.stdout
    expected = {"uncommitted": "VERSION", "untracked": "notes.txt", "local-commit": "box fix"}[kind]
    assert expected in result.stdout
    assert tree_digest(src) == before and git("rev-parse", "HEAD", cwd=src) == head


def test_the_box_mount_points_are_not_local_work(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    (src / "boot").mkdir()
    (src / "boot" / "x1.boot.json").write_text("")  # what Docker creates for the record's bind mount
    (src / "logs").mkdir()
    assert run_role(tmp_path, upstream, "v0.6.5").returncode == 0


def test_a_run_at_the_same_tag_leaves_local_work_alone_and_does_not_stop(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    (src / "VERSION").write_text("edited on the box\n")
    result = run_role(tmp_path, upstream, "v0.6.4")  # e.g. a boot-record-only bump
    assert result.returncode == 0, result.stdout[-2000:]
    assert (src / "VERSION").read_text() == "edited on the box\n"
