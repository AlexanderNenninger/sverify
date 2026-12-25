#!/usr/bin/env bash
# The built checker's source hashes follow an edit that changes no compiled
# module: a comment at the end of a source, or of an engine's lakefile (#5592).
# With nothing changed, Lake has nothing to build, and every source the checker
# hashes is one that Lake watches for it (`leanSources`). Run from the repository's
# root after `lake build substrait-check`; it restores the files it edits and
# leaves the checker of the last edit behind.
set -euo pipefail

checker=.lake/build/bin/substrait-check

# Each `<blob> <path>` line of `--sources` against the file here.
check_sources() {
  "$checker" --sources | while read -r blob path; do
    [ "$(git hash-object -- "$path")" = "$blob" ] || {
      echo "::error::$path changed, and the checker still lists its old hash" >&2
      exit 1
    }
  done
}

lake build --no-build substrait-check
check_sources
watched=$(lake query leanSources)
"$checker" --sources | while read -r _ path; do
  grep -qxF -- "$PWD/$path" <<<"$watched" || {
    echo "::error::the checker hashes $path, and leanSources in lakefile.lean leaves it out" >&2
    exit 1
  }
done
model=$("$checker" --model)

lean=core/Sverify/Core/Regex.lean
lakefile=engines/spark/lakefile.lean
# Copies, not `git checkout`: the files may hold work that isn't committed.
kept=$(mktemp -d)
cp -p "$lean" "$kept/lean"
cp -p "$lakefile" "$kept/lakefile"
trap 'cp -p "$kept/lean" "$lean"; cp -p "$kept/lakefile" "$lakefile"; rm -rf "$kept"' EXIT
echo "-- a comment" >>"$lean"
echo "-- a comment" >>"$lakefile"
lake build substrait-check
check_sources
if [ "$("$checker" --model)" = "$model" ]; then
  echo "::error::$lean changed, and the checker's model keeps its old hash" >&2
  exit 1
fi
