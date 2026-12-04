#!/usr/bin/env bash
# Static checks on the CI workflow: it runs on develop, release and PRs, and only develop
# auto-deploys, to test only, after every CI job passed (branch-deploy-flow, FR-PLAT-005).
# The single-quoted patterns below are literal workflow text.
# shellcheck disable=SC2016
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
ci="$here/../../.github/workflows/ci.yml"

# job <name>: the lines of one job, from its header to the next job header
job() { sed -n "/^  $1:\$/,/^  [a-z][a-z0-9_-]*:\$/p" "$ci"; }

check "CI runs on pushes to develop and release (AC-FR-PLAT-005-14)" \
  grep -qxF '    branches: [develop, release]' "$ci"
check "CI runs on every PR" grep -qxF '  pull_request:' "$ci"
check "a new develop push never cancels a running deploy" \
  grep -qxF "  cancel-in-progress: \${{ github.ref != 'refs/heads/develop' }}" "$ci"

gate="$(job test-deploy-gate)"
check "gate job exists" test -n "$gate"
check "gate runs only for pushes to develop (AC-FR-PLAT-005-01, -14)" \
  grep -qF "if: github.event_name == 'push' && github.ref == 'refs/heads/develop'" <<<"$gate"
check "gate waits for every CI job (AC-FR-PLAT-005-10, -11)" \
  grep -qF 'needs: [backend, frontend, contract, scripts, stack]' <<<"$gate"
check "gate checks the commit is still the develop head (AC-FR-PLAT-005-12)" \
  grep -qF 'bash scripts/is-branch-head.sh "$GITHUB_SHA" develop >>"$GITHUB_OUTPUT"' <<<"$gate"
check "gate exposes current" grep -qF 'current: ${{ steps.head.outputs.current }}' <<<"$gate"

deploy="$(job deploy-test)"
check "deploy-test job exists" test -n "$deploy"
check "deploy-test needs the gate" grep -qF 'needs: [test-deploy-gate]' <<<"$deploy"
check "deploy-test runs only for the current head" \
  grep -qF "if: needs.test-deploy-gate.outputs.current == 'true'" <<<"$deploy"
check "deploy-test calls the deploy workflow" grep -qF 'uses: ./.github/workflows/deploy.yml' <<<"$deploy"
check "deploy-test targets test (AC-FR-PLAT-005-10)" grep -qxF '      environment: test' <<<"$deploy"
check "deploy-test passes the Environment secrets" grep -qxF '    secrets: inherit' <<<"$deploy"
check "deploy-test may push images" grep -qxF '      packages: write' <<<"$deploy"
check "CI never targets production (comments aside)" \
  bash -c '! grep -v "^[[:space:]]*#" "$1" | grep -q production' _ "$ci"
check "only one job calls the deploy workflow" test "$(grep -c 'uses: ./.github/workflows/deploy.yml' "$ci")" -eq 1
finish
