"""Run INSIDE the release's app image (python from TAP's own venv): verify a kept boot record.

Checks the record's canonical sha256 against the declared one (req-tap-aws-boot-record-1/-2) and
runs TAP's credential-pattern scanner over it (req-tap-aws-boot-record-5, a backstop). Exit 0 when
both pass; 3 on a digest mismatch; 4 when the scanner flags a value. Prints masked findings only.
"""

import sys
from pathlib import Path

from tap.boot_records import canonical_digest
from tap.credential_patterns import format_matches, scan_text


def main(record: str, declared: str) -> int:
    path = Path(record)
    computed = canonical_digest(path)
    if computed != declared:
        print(f"boot record digest mismatch: declared {declared}, kept copy {computed}")
        return 3
    matches = scan_text(path.read_text(), path=path.name)
    if matches:
        print("boot record holds credential-shaped values (masked):")
        print(format_matches(matches))
        return 4
    print(f"boot record verified: {computed}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
