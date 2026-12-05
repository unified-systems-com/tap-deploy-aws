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


def run_role(tmp_path, upstream, tag, commit=None, between=None, mode="first-boot"):
    """Run the checkout role as a play would. mode first-boot: check and move at once. mode update:
    check, then (optionally) a person's change `between` the checks, then move with the stack-restart
    path pointed at a marker file instead of systemd."""
    commit = commit or git("rev-parse", f"{tag}^{{commit}}", cwd=upstream)
    role = ROOT / "playbook/roles/checkout"
    marker = tmp_path / "stack-started"
    if mode == "first-boot":
        tasks = f"""
    - ansible.builtin.include_role: {{name: "{role}"}}
      vars: {{tap_checkout_move_now: true}}"""
    else:
        between_task = (
            f"""
    - ansible.builtin.copy: {{dest: "{tmp_path / 'src' / 'tap' / between}", content: "made during downtime\\n", mode: "0644"}}"""
            if between else ""
        )
        tasks = f"""
    - ansible.builtin.include_role: {{name: "{role}"}}{between_task}
    - ansible.builtin.include_role: {{name: "{role}", tasks_from: move}}
      vars: {{tap_checkout_restart_on_refusal: true}}"""
    playbook = tmp_path / "p.yml"
    playbook.write_text(
        f"""- hosts: localhost
  gather_facts: false
  vars:
    tap_core_repo_url: "file://{upstream}"
    tap_src_dir: "{tmp_path / 'src' / 'tap'}"
    tap_checkout_box_paths: ["/boot/*.boot.json", "/logs/"]
    tap_stack_start_argv: [touch, "{marker}"]
    decl: {{release: {{core_tag: "{tag}", core_commit: "{commit}"}}}}
  tasks:{tasks}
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
    assert run_role(tmp_path, upstream, "v0.6.5", mode="update").returncode == 0
    assert (src / "VERSION").read_text() == "v0.6.5\n"
    assert git("rev-parse", "HEAD", cwd=src) == git("rev-parse", "v0.6.5^{commit}", cwd=upstream)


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
    result = run_role(tmp_path, upstream, "v0.6.5", mode="update")
    assert result.returncode != 0
    assert "holds local work" in result.stdout
    assert not (tmp_path / "stack-started").exists(), "the first check stops before downtime"
    expected = {"uncommitted": "VERSION", "untracked": "notes.txt", "local-commit": "box fix"}[kind]
    assert expected in result.stdout
    assert tree_digest(src) == before and git("rev-parse", "HEAD", cwd=src) == head


def test_the_box_mount_points_are_not_local_work(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    (src / "boot").mkdir()
    (src / "boot" / "x1.boot.json").write_text("")  # what Docker creates for the record's bind mount
    (src / "logs").mkdir()
    assert run_role(tmp_path, upstream, "v0.6.5", mode="update").returncode == 0


def test_a_run_at_the_same_tag_leaves_local_work_alone_and_does_not_stop(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    (src / "VERSION").write_text("edited on the box\n")
    result = run_role(tmp_path, upstream, "v0.6.4", mode="update")  # e.g. a boot-record-only bump
    assert result.returncode == 0, result.stdout[-2000:]
    assert (src / "VERSION").read_text() == "edited on the box\n"


def test_a_tag_that_names_another_commit_is_refused_before_cloning(tmp_path, upstream):
    wrong = git("rev-parse", "v0.6.5^{commit}", cwd=upstream)
    result = run_role(tmp_path, upstream, "v0.6.4", commit=wrong)
    assert result.returncode != 0
    real = git("rev-parse", "v0.6.4^{commit}", cwd=upstream)
    assert real in result.stdout and wrong in result.stdout
    assert not (tmp_path / "src" / "tap").exists(), "nothing cloned"


def test_an_annotated_tag_is_peeled_to_its_commit(tmp_path, upstream):
    git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "tag", "-a", "-m", "annotated", "v0.7.0", "v0.6.5", cwd=upstream)
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.7.0").returncode == 0
    assert git("rev-parse", "HEAD", cwd=src) == git("rev-parse", "v0.6.5^{commit}", cwd=upstream)


def test_work_that_appears_during_downtime_stops_the_move_and_restarts_the_stack(tmp_path, upstream):
    src = tmp_path / "src" / "tap"
    assert run_role(tmp_path, upstream, "v0.6.4").returncode == 0
    head = git("rev-parse", "HEAD", cwd=src)
    result = run_role(tmp_path, upstream, "v0.6.5", between="late-edit.txt", mode="update")
    assert result.returncode != 0
    assert "appeared in" in result.stdout and "late-edit.txt" in result.stdout
    assert (tmp_path / "stack-started").exists(), "the stack was brought back"
    assert git("rev-parse", "HEAD", cwd=src) == head, "the checkout did not move"
    assert (src / "late-edit.txt").read_text() == "made during downtime\n", "the work is untouched"
