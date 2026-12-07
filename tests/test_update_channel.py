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
