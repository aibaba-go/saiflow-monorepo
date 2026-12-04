#!/usr/bin/env bash
# Tests for scripts/is-branch-head.sh with a fake gh: an outdated develop commit is not
# auto-deployed (AC-FR-PLAT-005-12).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/lib.sh
source "$here/lib.sh"
script="$here/../is-branch-head.sh"

bin="$(mktemp -d)"
cat >"$bin/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_GH_LOG"
[ -n "${FAKE_GH_FAIL:-}" ] && exit 1
printf '%s\n' "$FAKE_GH_SHA"
GH
chmod +x "$bin/gh"
export PATH="$bin:$PATH" GITHUB_REPOSITORY=owner/repo FAKE_GH_LOG="$bin/gh.log"

out="$(FAKE_GH_SHA=abc123 bash "$script" abc123 develop 2>/dev/null)"; code=$?
check "head: exit 0" test "$code" -eq 0
check "head: current=true" test "$out" = "current=true"
check "asks the branch head of this repository" grep -qF 'repos/owner/repo/commits/develop' "$bin/gh.log"

err="$(FAKE_GH_SHA=def456 bash "$script" abc123 develop 2>&1 >/dev/null)"
out="$(FAKE_GH_SHA=def456 bash "$script" abc123 develop 2>/dev/null)"; code=$?
check "outdated: exit 0" test "$code" -eq 0
check "outdated: current=false" test "$out" = "current=false"
# shellcheck disable=SC2016  # "$1" expands inside bash -c
check "outdated: message names both commits" bash -c '[[ "$1" == *abc123* && "$1" == *def456* ]]' _ "$err"

code_of() { bash "$script" "$@" >/dev/null 2>&1; echo $?; }
check "gh fails → 2" test "$(FAKE_GH_FAIL=1 code_of abc123 develop)" -eq 2
check "empty head → 2" test "$(FAKE_GH_SHA='' code_of abc123 develop)" -eq 2
check "missing branch → 2" test "$(FAKE_GH_SHA=abc123 code_of abc123)" -eq 2
check "no arguments → 2" test "$(FAKE_GH_SHA=abc123 code_of)" -eq 2
check "gh fails: no current= line" test -z "$(FAKE_GH_FAIL=1 bash "$script" abc123 develop 2>/dev/null)"
rm -rf "$bin"
finish
