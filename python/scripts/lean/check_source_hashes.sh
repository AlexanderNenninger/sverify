#!/usr/bin/env bash
# The built checker's source hashes follow an edit that changes no compiled
# module: a comment at the end of a source, or of an engine's lakefile (#5592).
# And with nothing changed, Lake has nothing to build. Run from the repository's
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
model=$("$checker" --model)

lean=core/Sverify/Core/Regex.lean
lakefile=engines/spark/lakefile.lean
trap 'git checkout -q -- "$lean" "$lakefile"' EXIT
echo "-- a comment" >>"$lean"
echo "-- a comment" >>"$lakefile"
lake build substrait-check
check_sources
if [ "$("$checker" --model)" = "$model" ]; then
  echo "::error::$lean changed, and the checker's model keeps its old hash" >&2
  exit 1
fi
