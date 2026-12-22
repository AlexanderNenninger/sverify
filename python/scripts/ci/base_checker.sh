#!/usr/bin/env bash
# Main's checker for the speed comparison (docs/build-performance.md): the
# `substrait-check` artifact of the run on the merge's first parent, else the
# newest one of a main run whose Lean inputs equal the first parent's, else
# none, with a notice. Never built here: a build is 20 minutes and a batch's
# runs cancel main's, so the artifact is often missing (#5166).
#
# Needs REPO and GH_TOKEN; writes `sha=` and `found=true` to $GITHUB_OUTPUT
# (nothing but `sha=` when there is no baseline) and the checker to base-bin/.
set -euo pipefail
out=${GITHUB_OUTPUT:-/dev/stdout}
changes() { python3 "$(dirname "$0")/changes.py" "$@"; }

# A rerun's checkout may not be a merge: then there is no first parent.
git fetch -q --deepen=1 origin || true
if ! base=$(git rev-parse -q --verify 'HEAD^1'); then
  echo "::notice::No first parent to compare the checker's speed with"
  exit 0
fi
echo "sha=$base" >> "$out"

artifacts=$(gh api "repos/$REPO/actions/artifacts?name=substrait-check&per_page=100" \
  --jq '[.artifacts[] | select(.expired == false)
         | {run: .workflow_run.id, sha: .workflow_run.head_sha, branch: .workflow_run.head_branch,
            own: (.workflow_run.head_repository_id == .workflow_run.repository_id)}]') || artifacts='[]'

# The run on the first parent itself, from any branch, else main's newest run
# with the same Lean inputs (the artifacts come newest first). A fork's own
# `main` is no main: its binary would run here.
run=$(jq -r --arg base "$base" '[.[] | select(.sha == $base)][0].run // empty' <<< "$artifacts")
if [ -z "$run" ]; then
  for sha in $(jq -r '.[] | select(.branch == "main" and .own) | .sha' <<< "$artifacts" | awk '!seen[$0]++' | head -20); do
    git fetch -q --depth=1 origin "$sha" || continue
    files=$(git diff --name-only --no-renames "$sha" "$base") || continue
    if ! changes --cache-inputs <<< "$files" > /dev/null; then
      run=$(jq -r --arg sha "$sha" '[.[] | select(.sha == $sha)][0].run' <<< "$artifacts")
      base_used=$sha
      break
    fi
  done
fi

if [ -n "$run" ] && gh run download "$run" -R "$REPO" -n substrait-check -D base-bin; then
  chmod +x base-bin/substrait-check
  echo "Main's checker: the substrait-check artifact of run $run (${base_used:-$base})"
  echo "found=true" >> "$out"
else
  echo "::notice::No substrait-check artifact of main with the first parent's Lean inputs: the checker's speed is not compared"
fi
