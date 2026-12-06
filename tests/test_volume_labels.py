"""Every XFS label the playbook formats with fits XFS's 12-character limit.

The x1 first boot (2026-12-06) failed at `mkfs.xfs -L tap-plugin-data`: "Invalid value tap-plugin-data
for -L option". XFS caps a label at 12 characters, and nothing checked the name before a box ran it.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
XFS_LABEL_MAX = 12  # xfs_admin(8) and mkfs.xfs(8): a label is at most 12 characters


def test_every_volume_label_fits_xfs():
    group_vars = yaml.safe_load((ROOT / "playbook" / "group_vars" / "all.yml").read_text())
    labels = {k: v for k, v in group_vars.items() if k.endswith("_label")}
    assert labels, "no *_label variables found; the test is reading the wrong file"
    too_long = {k: v for k, v in labels.items() if len(str(v)) > XFS_LABEL_MAX}
    assert not too_long, f"XFS labels longer than {XFS_LABEL_MAX} characters: {too_long}"
