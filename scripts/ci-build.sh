#!/usr/bin/env bash
# CI: builds every check and package of the flake on drvthru (ADR 0052), ten
# at a time. Run by .github/workflows/ci.yml, which connects first.
#
# All targets are evaluated together, here. Each is a build of its own, so
# that one that fails doesn't keep the others from being built; what two of
# them share is built once. Nothing is copied to the runner.
#
# Every target gets a commit status if GH_TOKEN and STATUS_SHA are set.
set -euo pipefail

: "${DRVTHRU_CI:?the address of the programs that build on drvthru}"
summary=${GITHUB_STEP_SUMMARY:-/dev/stderr}
logs=$(mktemp -d)
export logs summary

build() {
  local name=$1 drv=$2 result=success words=Built
  # shellcheck disable=SC2154 # logs and summary come from the environment
  nix run "$DRVTHRU_CI#build" -- --no-copy --print-build-logs "$drv^*" >"$logs/$name" 2>&1 || {
    result=failure words=Failed
    touch "$logs/.failed"
  }
  {
    flock 9
    if [ "$result" = success ]; then
      echo "$name: built"
      echo "| $name | ✅ |" >>"$summary"
    else
      echo "::group::$name: failed"
      tail -n 300 "$logs/$name"
      echo "::endgroup::"
      echo "| $name | ❌ |" >>"$summary"
    fi
  } 9>"$logs/.lock"
  if [ -n "${GH_TOKEN:-}" ] && [ -n "${STATUS_SHA:-}" ]; then
    gh api --silent "repos/$GITHUB_REPOSITORY/statuses/$STATUS_SHA" \
      -f "state=$result" -f "context=nix / $name" -f "description=$words" \
      -f "target_url=$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID" ||
      echo "::warning::no commit status for $name"
  fi
}
export -f build

# Assigned, not piped: a failed evaluation has to end the job.
checks=$(nix eval --json .#checks.x86_64-linux --apply 'builtins.mapAttrs (_: d: d.drvPath)')
# release-parts only links packages that are built on their own.
packages=$(nix eval --json .#packages.x86_64-linux \
  --apply 'ps: builtins.mapAttrs (_: d: d.drvPath) (removeAttrs ps [ "release-parts" ])')

printf '| target | result |\n|---|---|\n' >>"$summary"
printf '%s\n%s\n' "$checks" "$packages" | jq -r 'to_entries[] | .key, .value' |
  xargs -n 2 -P 10 bash -c 'build "$@"' build

[ ! -e "$logs/.failed" ]
