#!/usr/bin/env bash
# Usage: require-deploy-branch.sh <environment> <git ref>
#   (in the deploy workflow: "${{ inputs.environment }}" "$GITHUB_REF")
# test deploys only from develop, production only from release (owner decision 2026-12-04,
# branch-deploy-flow, AC-FR-PLAT-005-13). Exits 1 otherwise.
set -euo pipefail

environment="${1:-}"
ref="${2:-}"

case "$environment" in
  test) allowed="refs/heads/develop" ;;
  production) allowed="refs/heads/release" ;;
  *) allowed="" ;;
esac

if [ -z "$allowed" ] || [ "$ref" != "$allowed" ]; then
  echo "deploy refused: '$ref' cannot be deployed to '$environment'" >&2
  exit 1
fi
echo "deploy branch ok: $ref → $environment"
