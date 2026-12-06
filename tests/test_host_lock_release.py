"""Every play that takes the host lock releases it however the run ends.

On the x1 box (2026-12-06) a first boot failed midway. Its lock holder (a transient systemd unit
running flock ... sleep infinity) lived on, because the release sat in post_tasks, which Ansible skips
once a task fails. The next run then waited for the lock forever.
"""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _includes(tasks, tasks_from):
    return [
        t for t in tasks or []
        if (t.get("ansible.builtin.include_role") or {}).get("name") == "host_lock"
        and (t.get("ansible.builtin.include_role") or {}).get("tasks_from") == tasks_from
    ]


@pytest.mark.parametrize("playbook", ["first-boot.yml", "update-tap.yml"])
def test_the_lock_is_released_in_always(playbook):
    (play,) = yaml.safe_load((ROOT / "playbook" / playbook).read_text())
    assert _includes(play.get("pre_tasks"), "acquire"), "the lock is taken first, in pre_tasks"
    assert not _includes(play.get("post_tasks"), "release"), "a release in post_tasks is skipped on failure"
    blocks = [t for t in play["tasks"] if "block" in t]
    assert len(blocks) == 1 and play["tasks"] == blocks, "all the work runs inside one block"
    assert _includes(blocks[0].get("always"), "release"), "the block's always releases the lock"
