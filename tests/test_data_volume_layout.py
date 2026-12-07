"""The data-volume role never re-owns Postgres's directory (x1, 2026-12-06).

tap-db's entrypoint chowns PGDATA to the postgres user at first start. A later run of this role (every
update runs it, with the database up) reset the directory to root 0700 and cut a running Postgres off
from its files: "could not open file global/pg_filenode.map".
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_postgres_is_created_once_and_never_re_owned():
    tasks = yaml.safe_load((ROOT / "playbook/roles/data_volume/tasks/main.yml").read_text())
    layout = next(t for t in tasks if t["name"].startswith("Lay out the data volume"))
    assert all(item["path"] != "postgres" for item in layout["loop"]), "the layout loop re-owns postgres/"
    create = next(t for t in tasks if "postgres" in str((t.get("ansible.builtin.file") or {}).get("path", "")))
    assert create.get("when") == "not tap_pgdata.stat.exists"
