#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

ruff check --no-cache --target-version py311 .github/scripts .github/tests
shellcheck .github/scripts/check-ci.sh skills/gitea/scripts/*.sh
for script in skills/gitea/scripts/*.sh; do
    if [[ ! -x "$script" ]]; then
        printf 'Bundled skill script is not executable: %s\n' "$script" >&2
        exit 1
    fi
done

actionlint
python3 -B .github/scripts/skill_lint.py
python3 -B -m unittest discover -s .github/scripts
python3 -B .github/tests/workflow_act.py
