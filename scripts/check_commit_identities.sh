#!/usr/bin/env bash
# Checks that every commit in the given revision range (default: HEAD) is authored and committed by Claude, or
# authored by Dependabot, and that its Co-authored-by and Signed-off-by trailers name no one else. The contributor
# list in the sidebar of the repository page counts committers as well as authors; see AGENTS.md.
set -euo pipefail

claude='Claude <noreply@anthropic.com>'
dependabot='dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>'
github='GitHub <noreply@github.com>'

identity_allowed() {
  case "$1" in
    "$claude" | Claude\ *\<noreply@anthropic.com\> | "$dependabot" | 'dependabot[bot] <support@github.com>') return 0 ;;
    *) return 1 ;;
  esac
}

failures=0
count=0
while IFS=$'\t' read -r sha author committer; do
  count=$((count + 1))
  if [[ "$author" == "$claude" && "$committer" == "$claude" ]]; then
    :
  elif [[ "$author" == "$dependabot" && ("$committer" == "$claude" || "$committer" == "$github") ]]; then
    :
  else
    echo "::error::$sha has author '$author' and committer '$committer'"
    failures=$((failures + 1))
  fi
  while IFS= read -r trailer; do
    [[ -z "$trailer" ]] && continue
    if ! identity_allowed "$trailer"; then
      echo "::error::$sha has a trailer that names '$trailer'"
      failures=$((failures + 1))
    fi
  done < <(git show -s --format='%(trailers:key=Co-authored-by,key=Signed-off-by,valueonly,unfold)' "$sha")
done < <(git log --format=$'%H\t%an <%ae>\t%cn <%ce>' "${@:-HEAD}")

if ((failures > 0)); then
  echo "$failures identity problem(s) in $count commit(s). Rewrite the commits as AGENTS.md describes." >&2
  exit 1
fi
echo "All $count commit(s) are attributed to Claude or Dependabot."
