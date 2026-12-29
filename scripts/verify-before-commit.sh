#!/usr/bin/env bash
set -euo pipefail

# Direct invocation of the tracked script only.
unset CDPATH
if [[ -L "${BASH_SOURCE[0]}" ]]; then
    printf 'Run the tracked verifier directly, not through a symlink.\n' >&2
    exit 1
fi
for var in GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR; do
    if [[ -n "${!var+x}" ]]; then
        printf 'Unsupported Git context: %s\n' "$var" >&2
        exit 1
    fi
done
script_dir=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=$(git -C "$script_dir" rev-parse --show-toplevel)
if [[ -z "$root" || "$script_dir" != "$root/scripts" ]]; then
    printf 'Unable to establish the verifier checkout root.\n' >&2
    exit 1
fi
cd -- "$root"

git diff --check
git diff --cached --check
if ! command -v python3 >/dev/null; then
    printf 'Required python3 interpreter is unavailable.\n' >&2
    exit 1
fi
python3 scripts/secret_scan.py
python3 tests/test_runner.py
if [[ ! -x .venv/bin/python ]]; then
    printf 'Required checkout-local .venv/bin/python is unavailable.\n' >&2
    exit 1
fi
.venv/bin/python tests/test_bridge.py
