#!/usr/bin/env bash
# Run the tests as the Wheels workflow does: from a copy of python/tests and
# python/tools outside the repository, against an install with the wheel's
# runtime extras (`all`) and the test
# dependencies listed here, nothing else. Tests
# that read repository files must carry `needs_repo` (tests/_repo.py); a
# test that imports a package missing below fails here.
#
#   wheel_tests.sh --wheel <path.whl> [--engine-wheel <path.whl>]... [--fast | --platform] [--one-case] [--shard <i/n>] [--python <version>] [pytest args...]
#   wheel_tests.sh --editable <python dir> [--fast | --platform] [--one-case] [--shard <i/n>] [--python <version>] [pytest args...]
#
# The engine packages (`engines/<engine>/`, #1189) install beside sverify:
# from their built wheels (`--engine-wheel`, one per package), or editable
# from the checkout with `--editable`. Their tests run with sverify's.
#
# `--fast` runs `poe test`'s set: no `slow` tests, the `dev` Hypothesis
# profile. Used by `.github/workflows/wheels.yml` (the built wheel) and by
# `outside-repo` in `.github/workflows/ci.yml` (an editable install, on every
# pull request that changes python/), so the two can't drift apart.
#
# `--platform` runs the tests marked `platform` alone, slow ones and every case
# included: those whose result can differ by operating system or processor
# (`PLATFORM` in `tests/_suite.py`).
#
# `--one-case` runs the first case of each parametrized test, and every case
# of the few `tests/_suite.py` lists (`EVERY_CASE`). `outside-repo` passes it:
# a test that reads the repository or lacks a package nearly always fails in
# its first case, and the nightly Wheels run tests every case on one wheel.
#
# `--shard 1/2` runs the first of two parts of the tests (`SVERIFY_SHARD`,
# `tests/_suite.py`). The Wheels workflow splits the whole suite that way.
set -euo pipefail

# The absolute path of a file, as uv reads it: Git Bash on Windows writes
# `/d/a/x`, which a `file://` URL keeps as it is, so take Windows' form there.
abs() {
  local dir
  dir=$(cd "$(dirname "$1")" && { pwd -W 2>/dev/null || pwd; })
  echo "$dir/$(basename "$1")"
}
# `file:///D:/a/x.whl` on Windows, `file:///a/x.whl` elsewhere.
uri() { local p; p=$(abs "$1"); echo "file:///${p#/}"; }

here=$(cd "$(dirname "$0")/../.." && pwd)
#: The engine packages whose tests run here (`python/pyproject.toml`'s `testpaths`).
engines=(polars spark duckdb snowflake)
#: Snowflake's package installs from the source, editable, in both modes: the
#: tests need its sources. The Wheels workflow builds and checks its wheel
#: apart (`check_packages.py snowflake`, #4256). Without a lake build there,
#: the editable install has no checker, as in the development environment, and
#: its profile tests skip.
install=(--with-editable "$here/../engines/snowflake[run]") python=() select=() wheel= editable= engine_wheels=() sources=() shard=
while [ $# -gt 0 ]; do
  case "$1" in
    --wheel)
      install+=(--with "sverify[all] @ $(uri "$2")"); wheel=$(uri "$2")
      sources=(--no-sources); shift 2 ;;
    --engine-wheel) install+=(--with "$(abs "$2")"); engine_wheels+=(--with "$(abs "$2")"); shift 2 ;;
    --editable)
      editable=1; install+=(--with-editable "$(cd "$2" && pwd)[all]")
      for e in polars spark duckdb; do install+=(--with-editable "$here/../engines/$e"); done
      shift 2 ;;
    --fast) export SVERIFY_PROFILE=dev; select=(-m "not slow"); shift ;;
    --platform) select=(-m platform); shift ;;
    --one-case) export SVERIFY_ONE_CASE=1; shift ;;
    --shard) shard="$2"; shift 2 ;;
    --python) python=(--python "$2"); shift 2 ;;
    *) break ;;
  esac
done
[ -n "$wheel$editable" ] || { echo "wheel_tests.sh: --wheel or --editable is required" >&2; exit 2; }

# The editable Snowflake package links a checker it finds in `.lake/build/bin`,
# and the tests then run against that one, with a profile the wheel's lacks
# (#4687). Build its wheel after this script, not before.
if [ -n "$wheel" ] && compgen -G "$here/../engines/snowflake/.lake/build/bin/*" > /dev/null; then
  echo "wheel_tests.sh: engines/snowflake/.lake/build/bin holds a checker, which the editable install would use instead of the wheel's (#4687); remove it or build Snowflake's wheel after the tests" >&2
  exit 2
fi

# A built wheel's checker checked the generated proofs (`substrait-check
# --build`, #3550): a build hook or lakefile that dropped
# `-Kcheck_generated=true` would ship them as `sorry`. An editable install
# builds them unchecked (python/hatch_build.py), so `--editable` skips this.
# And the snapshot of Lean's tables in the wheel is what that checker prints
# (ruling 529): the writers and the SQL lift read their templates from it, so a
# stale file would give SQL that no proof covers.
if [ -n "$wheel" ]; then
  # Without `SVERIFY_CHECKER`, so the wheel's own checker answers.
  env -u SVERIFY_CHECKER uv run --isolated --no-project ${python[@]+"${python[@]}"} --with "sverify @ $wheel" \
    python -c '
import json, subprocess, sys
from importlib import resources
from sverify import _lean_tables
from sverify._checker import _checker_source, generated_proofs
if not generated_proofs():
    sys.exit("wheel_tests.sh: the wheel'"'"'s checker did not check the generated proofs (#3550)")
checker, source = _checker_source()
if source != "bundled":
    sys.exit(f"wheel_tests.sh: the checker is {source}, not the wheel'"'"'s own")
files = {f.name.removesuffix(".json") for f in resources.files(_lean_tables).iterdir() if f.name.endswith(".json")}
if files != set(_lean_tables.EXPORTS):
    sys.exit(f"wheel_tests.sh: the snapshot holds {sorted(files)}, not {sorted(_lean_tables.EXPORTS)}")
for flag in sorted(files):
    out = subprocess.run([str(checker), f"--{flag}"], capture_output=True, check=True, timeout=300).stdout
    if json.loads(out) != _lean_tables.export(flag):
        sys.exit(f"wheel_tests.sh: {flag}.json in the wheel is not what its checker prints (ruling 529): run poe regen-lean-tables")
print(f"the snapshot of {len(files)} tables is the wheel checker'"'"'s")'
fi

# Resolved (`/private/var` on macOS), so `--rootdir` matches the working directory.
work=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$work"' EXIT
# The repository's layout, without the repository: `python/tests`,
# `python/tools` and each engine package's `tests`. The node ids are relative
# to `python/`, as in the repository.
mkdir -p "$work/python"
cp -r "$here/tests" "$work/python/tests"
cp -r "$here/tools" "$work/python/tools"
engine_tests=()
for e in "${engines[@]}"; do
  mkdir -p "$work/engines/$e"
  cp -r "$here/../engines/$e/tests" "$work/engines/$e/tests"
  engine_tests+=("../engines/$e/tests")
done
PYTHONPATH=$(cd "$work/python/tools" && { pwd -W 2>/dev/null || pwd; })
export PYTHONPATH
cd "$work/python"

# Each engine at the version `uv.lock` locks: the engine facts are probed at one version,
# and an install without the lock would take the newest of its range (#2592).
locked() {
  awk -v n="\"$1\"" '$0 == "name = " n { getline; gsub(/[^0-9.]/, "", $3); print $3; exit }' "$here/../uv.lock"
}

# The engine release canary (#2053) tests one engine release unpinned from the lock:
# WHEEL_TESTS_ENGINE is its requirement (`duckdb==2.0.2`, `polars==2.1.1`), which replaces
# that engine's pin.
pins=()
# deltalake too: a new release must not break every pull request at once.
for pkg in duckdb polars pyspark deltalake; do
  v=$(locked "$pkg")
  [ -n "$v" ] || { echo "wheel_tests.sh: no $pkg in uv.lock" >&2; exit 2; }
  case "${WHEEL_TESTS_ENGINE:-}" in "$pkg"==*) ;; *) pins+=(--with "$pkg==$v") ;; esac
done
[ -z "${WHEEL_TESTS_ENGINE:-}" ] || pins+=(--with "$WHEEL_TESTS_ENGINE")

# Hypothesis at the locked version too: its derandomized examples change
# with each release, so an unpinned one moves the tests under a green main.
pins+=(--with "hypothesis==$(locked hypothesis)")

# The test dependencies the installed package doesn't bring. Add one here
# when a test needs it, or skip the test with `pytest.importorskip`.
# Snowflake's editable package is a workspace member, so what it requires of
# sverify's packages would resolve to the workspace's folders (the root
# `[tool.uv.sources]`) and clash with `--wheel`'s and `--engine-wheel`'s:
# `sources` drops them all there. `--editable` installs those folders and keeps them.
# An exported `SVERIFY_SHARD` (CI's sharded jobs set it) would run a part of the tests unasked, and
# in `--wheel` mode an exported `SVERIFY_CHECKER` (the checker action sets it)
# would replace the wheel's own checker: both are dropped, and only `--shard` splits the run.
# Spark's JVM gets a 2 GB heap, as in CI's test jobs (`ci.yml`'s `PYSPARK_SUBMIT_ARGS`):
# its default 1 GB ran out parsing the nested CASE SQL of an exact sum's limb state,
# and failed the 12-21 nightly's three wheel tests with OutOfMemoryError (#4238).
export PYSPARK_SUBMIT_ARGS="${PYSPARK_SUBMIT_ARGS:---driver-memory 2g pyspark-shell}"
unset=(-u SVERIFY_SHARD)
[ -z "$wheel" ] || unset+=(-u SVERIFY_CHECKER)
env "${unset[@]}" ${shard:+"SVERIFY_SHARD=$shard"} uv run --isolated --no-project ${sources[@]+"${sources[@]}"} ${python[@]+"${python[@]}"} "${install[@]}" \
  "${pins[@]}" --with pytest --with pytest-xdist --with pyyaml --with mpmath \
  --with "pyiceberg[sql-sqlite]" \
  pytest -p no:cacheprovider -W "ignore:The 'future.infer_string' option is deprecated" \
  --rootdir "$work/python" \
  ${select[@]+"${select[@]}"} "$@" tests "${engine_tests[@]}"
