#!/usr/bin/env bash
# Tests for scripts/require-deploy-branch.sh: test deploys only from develop, production only
# from release (owner decision 2026-12-04, branch-deploy-flow, AC-FR-PLAT-005-13).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
script="$here/../require-deploy-branch.sh"

code() { bash "$script" "$@" >/dev/null 2>&1; echo $?; }

check "develop to test → 0" test "$(code test refs/heads/develop)" -eq 0
check "release to production → 0" test "$(code production refs/heads/release)" -eq 0
check "release to test → 1" test "$(code test refs/heads/release)" -eq 1
check "develop to production → 1" test "$(code production refs/heads/develop)" -eq 1
check "retired chore/ai-workflow-v2 → 1" test "$(code test refs/heads/chore/ai-workflow-v2)" -eq 1
check "tag with the branch name → 1" test "$(code test refs/tags/develop)" -eq 1
check "prefix match is not enough → 1" test "$(code production refs/heads/release-old)" -eq 1
check "unknown environment → 1" test "$(code staging refs/heads/develop)" -eq 1
check "no arguments → 1" test "$(code)" -eq 1
msg="$(bash "$script" production refs/heads/develop 2>&1)"
check "message names the ref" grep -qF 'refs/heads/develop' <<<"$msg"
check "message names the environment" grep -qF "'production'" <<<"$msg"
finish
