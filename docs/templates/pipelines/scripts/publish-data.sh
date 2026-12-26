#!/usr/bin/env bash
# Commit what changed in _data/ (the `data` branch) and push it.
#
#   scripts/publish-data.sh "<message>" [squash-after]
#
# Writers (refresh, previews, their cleanup) touch separate folders, so a
# push that loses a race replays its one commit onto the new tip. With
# `squash-after`, a branch with more commits than that is squashed into one
# commit and force-pushed: the data branch keeps the current files, and
# GitHub drops the old ones. Only the refresh workflow squashes.
set -euo pipefail

message=$1
squash_after=${2:-0}
if [ "$squash_after" -gt 100 ]; then
  # The count below reads at most 100 commits.
  echo "data: squash-after above 100 counts as 100"
  squash_after=100
fi
cd _data

# A run writes its own stage's folder (`STAGE`, as lake.yml sets it): a change
# anywhere else, staged, committed or not, fails the push instead of riding
# along (#5920). Production also publishes the catalog site, `_data/site`.
# (A stage with no files, a preview dropped before it ran, matches nothing.)
paths=("${STAGE:-.}")
[ "${STAGE:-}" = production ] && paths+=(site)
if [ -n "${STAGE:-}" ] && git rev-parse -q --verify origin/data >/dev/null; then
  # NUL-separated: git quotes a name outside plain ASCII otherwise.
  outside=()
  while IFS= read -r -d '' file; do
    inside=false
    for path in "${paths[@]}"; do
      case "$file" in "$path"/*) inside=true ;; esac
    done
    $inside || outside+=("$file")
  done < <({ git diff --no-renames --name-only -z origin/data; git ls-files -z --others --exclude-standard; })
  if [ "${#outside[@]}" -gt 0 ]; then
    echo "data: changes outside ${paths[*]}:" >&2
    printf '%s\n' "${outside[@]}" >&2
    exit 1
  fi
fi
for path in "${paths[@]}"; do git add -A -- "$path" 2>/dev/null || true; done
if git diff --cached --quiet; then
  echo "data: nothing changed"
  exit 0
fi
git commit --quiet -m "$message"

squash=false
if [ "$squash_after" -gt 0 ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
  # Commits on the remote branch, up to 100 (the clone is shallow).
  count=$(gh api "repos/$GITHUB_REPOSITORY/commits?sha=data&per_page=100" --jq length 2>/dev/null || echo 0)
  if [ "$count" -ge "$squash_after" ]; then
    squash=true
  fi
fi

for attempt in 1 2 3 4 5; do
  if $squash; then
    # One commit with the current files; the lease fails the push if another
    # writer pushed since the last fetch, and the loop replays onto theirs.
    root=$(git commit-tree 'HEAD^{tree}' -m "$message (data branch squashed)")
    if git push --quiet --force-with-lease="data:$(git rev-parse origin/data)" origin "$root:refs/heads/data"; then
      echo "data: squashed into one commit"
      exit 0
    fi
  elif git push --quiet origin HEAD:refs/heads/data; then
    echo "data: pushed"
    exit 0
  fi
  echo "data: push $attempt lost a race; replaying onto the new tip"
  sleep $((attempt * 3))
  git fetch --quiet --depth 1 origin data
  git rebase --quiet --onto origin/data HEAD~1
done
echo "data: could not push after 5 attempts" >&2
exit 1
