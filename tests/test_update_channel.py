"""deploy update-tap runs the update play on the box through SSM Run Command (aws-box Q131, tap#1802)."""
from pathlib import Path

CLI = (Path(__file__).resolve().parent.parent / "cli" / "deploy").read_text()


def _update_tap_source() -> str:
    start = CLI.index("def cmd_update_tap(")
    return CLI[start:CLI.index("\ndef ", start + 1)]


def test_update_tap_uses_no_ssh_and_no_instance_connect_key():
    body = _update_tap_source()
    for banned in ("ec2-instance-connect", "AWS-StartSSHSession", "ssh-keygen", "ansible_ssh"):
        assert banned not in body, f"update-tap must not use {banned} (SELinux refuses EIC on AL2027, tap#1802)"
    assert "_ssm(" in body


def test_recap_is_found_by_its_counters_not_by_position():
    """Ansible ends the recap with a blank line; `grep -A2 | tail -1` returned it and failed a good run."""
    body = _update_tap_source()
    assert "tail -1" not in body
    assert "grep 'ok='" in body


def test_update_tap_prepares_under_the_host_lock():
    body = _update_tap_source()
    assert "flock -n {LOCK_FILE}" in body
    assert CLI.index("ALIVE=") < CLI.index("PLAY RECAP/,$p")


def test_update_tap_needs_only_terraform_and_aws_on_the_runner():
    assert '"ansible-playbook", "ssh-keygen"' not in CLI


def test_the_play_checks_its_inputs_under_the_lock():
    """Closes the gap between lock-held preparation and the play's own lock (AI review of tap PR 1819)."""
    assert "tap_expected_declaration_sha256=" in _update_tap_source()
    play = (Path(__file__).resolve().parent.parent / "playbook" / "update-tap.yml").read_text()
    assert play.index("Refuse unless the prepared declaration and checkout are this run's") < play.index(
        "Hand the host the declaration under review"
    )


def test_the_play_runs_from_this_runs_own_copy():
    """A later preparation moving the shared checkout must not change the play Ansible loads (PR 3 review)."""
    body = _update_tap_source()
    assert "cp -a {src}/playbook {rundir}/playbook" in body
    assert 'f"cd {rundir}/playbook' in body
    # The copy is part of `prepare`, which runs under `flock -n`; the launch line comes after it.
    assert body.index("cp -a {src}/playbook") < body.index("start = [")

