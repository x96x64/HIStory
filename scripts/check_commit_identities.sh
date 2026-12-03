#!/usr/bin/env bash
# Fails when a commit in the given revision range (default: HEAD) names the maintainer as author, committer, or in a
# Co-authored-by or Signed-off-by trailer. The maintainer's own work is committed as Claude so that the maintainer
# never appears in the contributor list of the repository page; other contributors commit under their own names and
# are not checked. See AGENTS.md.
#
# Git alone sees only the maintainer's GitHub noreply address. When GITHUB_REPOSITORY is set and `gh` can reach the
# API (as in CI), the script also asks GitHub which account each commit belongs to, which covers every address linked
# to the maintainer's account.
set -euo pipefail

maintainer="${MAINTAINER:-x96x64}"
noreply="^([0-9]+\+)?${maintainer}@users\.noreply\.github\.com$"
failures=0

report() {
  echo "::error::$1"
  failures=$((failures + 1))
}

# A failing rev-list must stop the script instead of leaving an empty list that would pass.
revisions=$(git rev-list "${@:-HEAD}")
mapfile -t commits <<<"$revisions"
[[ -z "${commits[0]}" ]] && commits=()

for sha in "${commits[@]}"; do
  while IFS=$'\t' read -r role email; do
    [[ -z "$email" ]] && continue
    if [[ "${email,,}" =~ $noreply ]]; then
      report "$sha names the maintainer as $role ($email)"
    fi
  done < <(
    git show -s --format=$'author\t%ae%ncommitter\t%ce' "$sha"
    git show -s --format='%(trailers:key=Co-authored-by,key=Signed-off-by,valueonly,unfold)' "$sha" |
      sed -n 's/.*<\(.*\)>.*/trailer\t\1/p'
  )
done

if [[ -n "${GITHUB_REPOSITORY:-}" && ${#commits[@]} -gt 0 ]]; then
  declare -A wanted=()
  for sha in "${commits[@]}"; do wanted[$sha]=1; done
  remaining=${#commits[@]}
  page=1
  while ((remaining > 0)); do
    lines=$(gh api "repos/$GITHUB_REPOSITORY/commits?sha=${commits[0]}&per_page=100&page=$page" \
      --jq '.[] | [.sha, (.author.login // ""), (.committer.login // "")] | @tsv')
    [[ -z "$lines" ]] && break
    while IFS=$'\t' read -r sha author committer; do
      [[ -z "${wanted[$sha]:-}" ]] && continue
      unset "wanted[$sha]"
      remaining=$((remaining - 1))
      [[ "${author,,}" == "${maintainer,,}" ]] && report "$sha has the maintainer's account ($author) as author"
      [[ "${committer,,}" == "${maintainer,,}" ]] && report "$sha has the maintainer's account ($committer) as committer"
    done <<<"$lines"
    page=$((page + 1))
  done
  if ((remaining > 0)); then
    report "GitHub did not list $remaining of the commits, so their accounts were not checked"
  fi
fi

if ((failures > 0)); then
  echo "$failures problem(s) in ${#commits[@]} commit(s). Rewrite the commits as AGENTS.md describes." >&2
  exit 1
fi
echo "None of the ${#commits[@]} commit(s) names the maintainer."
