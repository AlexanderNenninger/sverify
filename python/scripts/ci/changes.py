"""Which of CI's jobs a change can affect: the routing of `ci.yml`'s `changes` job.

Two tables decide it. `AREAS` names groups of paths, each a regular
expression over a path relative to the repository's root. `JOBS` says which
areas each job reads: a job runs when a changed file is in an area it reads,
or, for the jobs `Skips` describes, when a changed file is outside the docs,
the ledgers and the areas it skips. The jobs `Reads(..., batch=True)`
describes run in full in a merge batch (`batch/*`) and, on another pull
request, only when it changes their own inputs: the batch is where they gate.

    git diff --name-only "$BASE"...HEAD | python3 python/scripts/ci/changes.py \
        --event pull_request --base-ref main --head-ref my-branch >> "$GITHUB_OUTPUT"

prints one `name=value` line per output of the `changes` job. With
`--cache-inputs` it prints the changed files that a push to main must build
to keep main's Lean caches warm, and exits 1 when there are none. With
`--lean-hash` it prints the hash of the Lean inputs (`LEAN`) that keys the
Lean caches, so the routing and the caches share one definition of a Lean
input.

`python/tests/test_ci_changes.py` checks the routing. The script reads only
the standard library, so CI runs it with the runner's own Python.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

_SRC = r"python/src/sverify"
_TESTS = r"python/tests"

#: The Lean inputs: every `.lean` file, lakefile, manifest and toolchain of
#: the root package and the packages it requires, so not float-bounds' (the
#: `floats` job's), the regen scripts' under `python/` or the outside engine
#: template's (`outside-engine.yml`). The root's `SubstraitCheckExamples`
#: library is under `docs/templates/engine/` and is one. So is a file a
#: Lean source embeds with `include_str` (`test_lean_reads_only_lean_inputs`).
LEAN = (
    r"^(?!(float-bounds|python|docs/templates/engine/outside)/)"
    r"(.*\.lean|(.*/)?(lakefile\.(lean|toml)|lake-manifest\.json|lean-toolchain)"
    r"|tests/(contracts|compose)/[^/]+\.json)$"
)

_LEAN_SETUP = r"^(\.github/actions/setup-lean/|python/scripts/lean/packages\.py$)"

#: Area name -> the paths in it.
AREAS: dict[str, str] = {
    # `docs/`'s own pages: the folders under it (the notebooks, the templates,
    # the decisions, the upstream records) are areas of their own.
    "docs": r"^(docs/[^/]+$|docs/(theorems|changelog\.d)/|\.claude/|[^/]+\.md$)",
    "ledger": (
        r"^(docs/upstream/|engines/((areas|case-differences|fact\.schema)\.json|README\.md)$"
        r"|engines/[^/]+/(facts|probes|replay)/)"
    ),
    # Under a ledger folder, but read by `duckdb-replay` as its baseline.
    "replay-inputs": r"^engines/duckdb/replay/benchmarks\.json$",
    # What each replay tests, the lift or the Polars translation, and what it
    # runs from: its tools and ledgers.
    "duckdb-replay": (
        rf"^({_SRC}/sql_lift/|engines/duckdb/replay/"
        r"|python/tools/sverify_dev/(slt|duckdb_replay|replay_ledger|lift|_git|generated)\.py$"
        r"|engines/duckdb/src/sverify_duckdb/declared\.py$"
        r"|python/tools/sverify_dev/duckdb_replay_shards\.json$)"
    ),
    "polars-replay": (
        r"^(engines/polars/(src|replay)/"
        r"|python/tools/sverify_dev/(polars_tests|replay_ledger|_git|generated)\.py$)"
    ),
    "bench": r"^python/tools/sverify_dev/bench\.py$",
    # The areas only one job, or no job but `test (core)` and `test (duckdb)`,
    # can read. Not Snowflake's packaging, which the shared environment installs.
    "snowflake": (
        rf"^(engines/snowflake/(?!pyproject\.toml$|hatch_build\.py$)"
        rf"|\.github/actions/snowflake-manifest/|{_TESTS}/test_sql_snowflake\.py$)"
    ),
    # What `test (snowflake)` tests beside its own area and Lean: the SQL
    # writer, the shared lift its front-end is built on, and sverify-dbt and the
    # OpenLineage reader, which hand it a project's or an event's SQL.
    "snowflake-inputs": (
        rf"^({_SRC}/(sql(_lift)?/|openlineage\.py$)|dbt/src/|engines/snowflake/"
        rf"|{_TESTS}/(_snowflake|test_backends)\.py$)"
    ),
    # The engine packages (#1189): their Python, tests, facts and probes.
    "spark": rf"^(engines/spark/|{_TESTS}/spark_session\.py$)",
    # What the Spark shard skips of Polars: not what Polars runs from, its
    # Python, Lean and packaging, since `test_sql_spark.py` compares Spark
    # with Polars.
    "polars": (
        r"^(engines/polars/(?!(src|Sverify)/|pyproject\.toml$|lake|lean-toolchain$)"
        r"|python/tools/sverify_dev/probe_polars\.py$)"
    ),
    # `poe test-notebooks` also runs the catalogue's notebook.
    "notebooks": r"^(docs/notebooks/|catalogue/)",
    # sverify-dbt, a package of its own.
    "dbt": r"^(dbt/|python/scripts/ci/dbt_replay_crashed\.py$)",
    # The pipeline template, which only the `template` job reads.
    "template": r"^docs/templates/(pipelines|orchestrators)/",
    "lean": LEAN,
    # The build budget and the checker's speed, which `lean` and `checker` run.
    "lean-checks": (
        r"^(python/scripts/lean/(lean_timings\.py|lean-budget\.json|checker_speed\.py"
        r"|check_source_hashes\.sh)$"
        r"|tests/checker-speed/)"
    ),
    # How `lean` sets Lean up: the action and the packages it reads.
    "lean-setup": _LEAN_SETUP,
    # What names and keys the Lean caches: a change here starts them afresh.
    "lean-cache": rf"{_LEAN_SETUP}|^\.github/actions/(build-checker|snowflake-manifest)/",
    # The axioms' table and its checker, which `lean` runs (#1088).
    "trust": (
        r"^(docs/(trusted-base|review-guide)\.md|python/tools/sverify_dev/trusted_base\.py)$"
    ),
    # The generated lowerings, the scripts that write them (`poe regen-lowering`) and
    # Lean's version, since the search keeps what its tactics prove.
    "lowerings": (
        r"^(lean-toolchain$|engines/(duckdb|polars|spark)/Sverify/[^/]+/LoweringOn/|python/scripts/lean/RegenLowering[^/]*\.lean$)"
    ),
    "float-bounds": r"^float-bounds/",
    # float-bounds requires the core and the analysis packages.
    "float-bounds-build": (
        r"^((core|analysis)/(lakefile\.toml|lake-manifest\.json)$|lean-toolchain$"
        r"|\.github/actions/setup-lean/)"
    ),
    # The shared actions of the jobs that run sverify.
    "ci-actions": r"^\.github/actions/(checker|setup-uv)/",
    "ci": r"^\.github/workflows/ci\.yml$",
    "lock": r"^(uv\.lock|pyproject\.toml)$",
    # What makes the wheels differ from the source: the packaging, the
    # package's data files and the engine packages' code, which the base
    # install must import without them (#3396). A test that reads a repository
    # file without `needs_repo` fails `outside-repo` in its merge batch.
    "packaging": (
        r"^(\.python-version$|python/(pyproject\.toml|hatch_build\.py"
        r"|scripts/release/wheel_tests\.sh)"
        r"|python/src/.*\.(json|proto|md|toml|txt|ya?ml)$"
        r"|engines/[^/]+/(pyproject\.toml$|src/))"
    ),
    # The `sverify check` action and the pre-commit hook, and the CLI they run.
    # The `action` job also checks the dbt example project.
    "action": (
        r"^(distribution/github-action/|\.pre-commit-hooks\.yaml$|python/src/sverify/cli/"
        r"|dbt/examples/shop/)"
    ),
    # The tour's dbt notebook runs in `dbt`, and a test there compares the dbt
    # guide's sample output with a check. sverify-dbt also reads sverify and
    # what the checker proves: the merge batch runs it on those.
    "dbt-inputs": r"^(docs/notebooks/08_dbt\.py|docs/how-to-dbt\.md)$",
    # Every module of the package and the engine packages, which `no-duckdb`
    # imports, its test and its comparison of reports.
    "no-duckdb": (
        rf"^({_SRC}/|engines/[^/]+/src/|{_TESTS}/test_no_duckdb\.py$"
        r"|python/scripts/ci/engine_free_reports\.py$)"
    ),
    "evidence-inputs": (
        r"^(python/tools/sverify_dev/(ibis_replay|substrait_validator|spark_replay)\.py$"
        r"|python/tests/(ibis_replay/|substrait_validator\.json$)|engines/spark/replay/)"
    ),
}

_COMPILED = {name: re.compile(pattern) for name, pattern in AREAS.items()}


def area_of(path: str, area: str) -> bool:
    return _COMPILED[area].search(path) is not None


@dataclass(frozen=True)
class Reads:
    """A job that runs when a changed file is in one of `areas`, and always in
    a merge batch when `batch`."""

    areas: tuple[str, ...]
    batch: bool = False


@dataclass(frozen=True)
class Skips:
    """A job that runs when a changed file is outside the docs, the ledgers
    and `areas`, or is one of the replay's inputs."""

    areas: tuple[str, ...]


_UNREAD = ("notebooks", "dbt", "template")

#: What every batch-gated job reads on a pull request beside its own inputs:
#: the dependencies and CI itself.
_SETUP = ("lock", "ci", "ci-actions")

#: Job flag -> the areas it reads. `floats` and `lowerings` also read the Lean
#: files their sources import (`DEPS`).
JOBS: dict[str, Reads | Skips] = {
    "proofs": Reads(("lean", "lean-checks", "lean-setup", "trust", "ci")),
    "floats": Reads(("float-bounds", "float-bounds-build", "ci")),
    "lowerings": Reads(("lowerings", "lean-setup", "ci")),
    # The `test` matrix's engines.
    "polars": Skips(("spark", "snowflake", *_UNREAD)),
    "spark": Skips(("polars", "snowflake", *_UNREAD)),
    "snowflake": Reads(
        ("snowflake", "snowflake-inputs", "lean", "lean-setup", *_SETUP), batch=True
    ),
    # The base install imports every module of sverify without DuckDB (#3396).
    "noduckdb": Reads(("no-duckdb", "packaging", *_SETUP), batch=True),
    # Gated in the merge batch: on a pull request they run only on their own
    # inputs, since they rarely fail where `test` passes.
    "replay": Reads(("duckdb-replay", *_SETUP), batch=True),
    "polarsreplay": Reads(("polars-replay", *_SETUP), batch=True),
    "notebooks": Reads(("notebooks", *_SETUP), batch=True),
    "bench": Reads(("bench", *_SETUP), batch=True),
    "template": Reads(("template", *_SETUP), batch=True),
    "python": Reads(("packaging", *_SETUP), batch=True),
    "action": Reads(("action", *_SETUP), batch=True),
    "dbt": Reads(("dbt", "dbt-inputs", *_SETUP), batch=True),
    "evidence": Reads(("evidence-inputs", *_SETUP), batch=True),
    "dbtreplay": Reads(("dbt", *_SETUP), batch=True),
}

#: The outputs a run outside a pull request sets true, everything else false.
FLAGS = (
    "code",
    "floats",
    "lowerings",
    "proofs",
    "replay",
    "polarsreplay",
    "notebooks",
    "bench",
    "template",
    "dbt",
    "dbtreplay",
    "evidence",
    "python",
    "noduckdb",
    "action",
)

_IMPORT = re.compile(r"^((public|meta|private) )*import (Sverify\.[A-Za-z0-9_.]+)", re.M)


def _packages(root: Path = ROOT) -> list[str]:
    """The Lean packages: `packages` of python/scripts/lean/packages.py."""
    path = root / "python" / "scripts" / "lean" / "packages.py"
    spec = importlib.util.spec_from_file_location("lean_packages", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.packages(root)


def lean_deps(sources: Iterable[Path], root: Path = ROOT) -> set[str]:
    """The packages' files the Lean files `sources` import, transitively."""
    packages = _packages(root)
    todo = [m.group(3) for f in sources for m in _IMPORT.finditer(f.read_text())]
    seen: set[str] = set()
    files: set[str] = set()
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        for package in packages:
            rel = f"{package}/{module.replace('.', '/')}.lean"
            if (root / rel).is_file():
                files.add(rel)
                todo += [m.group(3) for m in _IMPORT.finditer((root / rel).read_text())]
    return files


def float_deps(root: Path = ROOT) -> set[str]:
    """The files float-bounds' bridge imports."""
    return lean_deps((root / "float-bounds").rglob("*.lean"), root)


def lowering_deps(root: Path = ROOT) -> set[str]:
    """The files the lowerings' generator reads."""
    return lean_deps((root / "python" / "scripts" / "lean").glob("RegenLowering*.lean"), root)


#: The jobs that also read what their Lean sources import.
DEPS = {"floats": float_deps, "lowerings": lowering_deps}

_NAMED = re.compile(r'\bROOT((?: / "[^"/]+")+)')


@functools.cache
def _named_paths(root: Path) -> frozenset[str]:
    """Every `ROOT / "a" / "b"` path the tests name, as `a/b`."""
    tests = [*(root / "python" / "tests").rglob("*.py"), *root.glob("engines/*/tests/**/*.py")]
    return frozenset(
        "/".join(re.findall(r'"([^"]+)"', m.group(1)))
        for f in tests
        for m in _NAMED.finditer(f.read_text(encoding="utf-8"))
    )


def tests_read(path: str, root: Path = ROOT) -> bool:
    """A page a test reads: one it names, as `ROOT / "docs" / "x.md"`, or one
    in a folder of docs/ it names, as `test_readme.py` globs docs/theorems/.
    `ROOT / "docs"` itself doesn't count: the tests that walk every page
    would make every page code."""
    if not path.endswith(".md"):
        return False
    named = _named_paths(root)
    parts = path.split("/")
    folders = ("/".join(parts[:i]) for i in range(2, len(parts)))
    return path in named or (parts[0] == "docs" and any(f in named for f in folders))


def ci_tests(root: Path = ROOT) -> tuple[tuple[str, int], ...]:
    """CI's `test` jobs and their shards: `CI_TESTS` of python/tests/_backends.py."""
    spec = importlib.util.spec_from_file_location("_backends", root / _TESTS / "_backends.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CI_TESTS


def matrix(skip: Iterable[str] = (), root: Path = ROOT) -> str:
    """The `test` matrix: every job of `CI_TESTS` but those whose first
    backend `skip` names, a sharded one as one entry per shard."""
    jobs = [(job, n) for job, n in ci_tests(root) if job.split()[0] not in skip]
    names = ",".join(f'"{job}"' for job, n in jobs if n == 1)
    shards = ",".join(
        f'{{"backends":"{job}","shard":"{i}/{n}"}}'
        for job, n in jobs
        if n > 1
        for i in range(1, n + 1)
    )
    return f'{{"backends":[{names}],"include":[{shards}]}}'


def runs(job: Reads | Skips, files: list[str], batch: bool) -> bool:
    if isinstance(job, Skips):
        skipped = ("docs", "ledger", *job.areas)
        return any(
            area_of(f, "replay-inputs") or not any(area_of(f, a) for a in skipped) for f in files
        )
    return (job.batch and batch) or any(area_of(f, a) for f in files for a in job.areas)


def pull_request(
    files: list[str], head_ref: str, root: Path = ROOT, base_ref: str = "main"
) -> dict[str, str]:
    """The outputs for a pull request into main or a release branch. A release
    branch counts as main, so a pull request into one runs the batch's gates."""
    out: dict[str, bool | str] = {"ledger": False, "upstack": False}
    code = any(
        not (area_of(f, "docs") or area_of(f, "ledger"))
        or (not area_of(f, "ledger") and tests_read(f, root))
        or area_of(f, "replay-inputs")
        or (area_of(f, "docs") and area_of(f, "dbt-inputs"))
        for f in files
    )
    out["code"] = code
    if not code:
        out["ledger"] = any(area_of(f, "ledger") or area_of(f, "docs") for f in files)
    batch = head_ref.startswith("batch/") or base_ref.startswith("release/")
    out["batch"] = batch
    flags = {name: runs(job, files, batch) for name, job in JOBS.items()}
    for name, deps in DEPS.items():
        flags[name] = flags[name] or not deps(root).isdisjoint(files)
    skip = [engine for engine in ("polars", "snowflake", "spark") if not flags.pop(engine)]
    out["matrix"] = matrix(skip, root)
    out.update(flags)
    return {k: str(v).lower() if isinstance(v, bool) else v for k, v in out.items()}


def outputs(
    event: str, base_ref: str, head_ref: str, files: list[str], tested: bool = False
) -> dict[str, str]:
    """Every output of the `changes` job. `tested`: a push to main whose tree a
    passing pull request run already tested (the job checks it)."""
    base = {"ledger": "false", "upstack": "false"}
    if event != "pull_request":
        if tested:
            return base | dict.fromkeys(FLAGS, "false") | {"matrix": '{"backends":["duckdb"]}'}
        return base | dict.fromkeys(FLAGS, "true") | {"matrix": matrix()}
    if base_ref != "main" and not base_ref.startswith("release/"):
        print(
            f"Base is {base_ref}: static only until the pull request targets main.", file=sys.stderr
        )
        return base | {"code": "false", "floats": "false", "lowerings": "false", "upstack": "true"}
    return pull_request(files, head_ref, base_ref=base_ref)


def cache_inputs(files: Iterable[str]) -> list[str]:
    """The changed files a push to main builds for main's Lean caches: the
    Lean inputs, float-bounds' and the caches' own paths and keys."""
    return [f for f in files if any(area_of(f, a) for a in ("lean", "float-bounds", "lean-cache"))]


def lean_inputs(root: Path = ROOT) -> list[str]:
    """The Lean inputs in the working tree: its files, untracked ones
    included, that git doesn't ignore (so no `.lake`)."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return sorted(f for f in set(listed.split("\0")) if f and area_of(f, "lean"))


def lean_hash(extra: Iterable[str] = (), root: Path = ROOT) -> str:
    """A hash of the Lean inputs and the files `extra` names, path and bytes:
    the key of the Lean caches (`setup-lean`, `build-checker`,
    `snowflake-manifest`)."""
    h = hashlib.sha256()
    for f in sorted({*lean_inputs(root), *extra}):
        if (root / f).is_file():
            h.update(f.encode() + b"\0" + hashlib.sha256((root / f).read_bytes()).digest())
    return h.hexdigest()


def main(argv: list[str] | None = None, stdin: Iterable[str] = sys.stdin) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--event", default="pull_request")
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--head-ref", default="")
    parser.add_argument("--tested", action="store_true", help="the tree was tested (push)")
    parser.add_argument("--cache-inputs", action="store_true", help=cache_inputs.__doc__)
    parser.add_argument(
        "--lean-hash", nargs="*", metavar="FILE", help="print the Lean inputs' hash, with FILEs"
    )
    args = parser.parse_args(argv)
    if args.lean_hash is not None:
        print(lean_hash(args.lean_hash))
        return 0
    files = [line.strip() for line in stdin if line.strip()]
    if args.cache_inputs:
        found = cache_inputs(files)
        print("\n".join(found))
        return 0 if found else 1
    for key, value in outputs(args.event, args.base_ref, args.head_ref, files, args.tested).items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
