#!/usr/bin/env bash
# Usage: is-branch-head.sh <sha> <branch>   (needs GITHUB_REPOSITORY and GH_TOKEN)
# Prints current=true when <sha> is still the head of <branch>, current=false otherwise, for
# $GITHUB_OUTPUT: CI auto-deploys develop to TEST only for its head commit (branch-deploy-flow,
# AC-FR-PLAT-005-12). Exits 2 when the head cannot be read, so the CI run fails visibly.
set -uo pipefail

sha="${1:-}"
branch="${2:-}"
if [ -z "$sha" ] || [ -z "$branch" ]; then
  echo "usage: is-branch-head.sh <sha> <branch>" >&2
  exit 2
fi

if ! head="$(gh api "repos/${GITHUB_REPOSITORY:?}/commits/$branch" --jq .sha)" || [ -z "$head" ]; then
  echo "cannot read the head of $branch" >&2
  exit 2
fi

if [ "$head" = "$sha" ]; then
  echo "current=true"
else
  echo "$sha is no longer the head of $branch ($head); not deploying it" >&2
  echo "current=false"
fi
