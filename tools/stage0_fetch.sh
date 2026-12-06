#!/bin/sh
# Stage-0's fetch of the boot record, run INSIDE the release's app image as a one-off container
# (aws-box Q97a, 2026-12-04; req-tap-aws-boot-record, req-tap-aws-first-boot-6).
#
# For a private record (a credential name given), it first installs the deploy release's pinned
# aws-secrets-source requirements with --require-hashes into a throwaway target directory on the
# container's tmpfs: outside the image's venv, never persisted, and a hash mismatch fails the fetch.
# The provider is then put on the import path, so stage-0 resolves the token in memory from Secrets
# Manager through the container-credentials service. The directory goes with the container.
#
# usage: stage0_fetch.sh <repo-url> <path> <commit> <sha256> [<credential-name>]
set -eu
REQUIREMENTS="${TAP_SECRET_SOURCE_REQUIREMENTS:-/run/tap-secret-source/requirements.txt}"
TARGET="${TAP_SECRET_SOURCE_TARGET:-/tmp/tap-secret-source}"
OUT="${TAP_STAGE0_OUT:-/stage/boot}"
[ "$#" -eq 4 ] || [ "$#" -eq 5 ] || { echo "usage: $0 <repo> <path> <commit> <sha256> [<credential>]" >&2; exit 64; }

if [ "$#" -eq 5 ]; then
    # --no-config: the image's /app/pyproject.toml declares uv constraint-dependencies (pydantic<3, ...),
    # which uv applies from the working directory; unhashed constraints fail --require-hashes (x1,
    # 2026-12-06). The lock alone decides what is installed.
    uv pip install --quiet --no-config --no-cache --python "$(command -v python)" --target "$TARGET" \
        --require-hashes -r "$REQUIREMENTS"
    PYTHONPATH="$TARGET${PYTHONPATH:+:$PYTHONPATH}"
    export PYTHONPATH
    exec python -m tap.boot_pointer --repo "$1" --path "$2" --commit "$3" --sha256 "$4" --out "$OUT" --credential "$5"
fi
exec python -m tap.boot_pointer --repo "$1" --path "$2" --commit "$3" --sha256 "$4" --out "$OUT"
