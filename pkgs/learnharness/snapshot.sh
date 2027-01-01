#!/usr/bin/env bash
# Regenerate the local fork delta without changing the checkout's index or
# importing ignored files (profiles, credentials, node_modules, .next, ...).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "${1:?usage: snapshot.sh /path/to/learnharness}"
rev=$(<"$here/revision")
git merge-base --is-ancestor "$rev" HEAD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export GIT_INDEX_FILE="$scratch/index"
git read-tree HEAD
git add -u -- .
# Only these reviewed additions belong to the not-yet-published source tree.
git add -- scripts/lib/codex-smoke.mjs tests/codex-accounts.test.ts \
	tests/helpers/{codex-wire,offline-codex,offline-dictation}.ts
git diff --cached --check "$rev"
git diff --cached --no-ext-diff --no-textconv --no-renames --full-index --binary "$rev" |
	gzip -n -9 >"$scratch/codex-only.patch.gz"
mv "$scratch/codex-only.patch.gz" "$here/"
