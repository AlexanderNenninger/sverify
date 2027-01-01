"""CI's routing (`python/scripts/ci/changes.py`): which jobs a change runs."""

import importlib.util
import json
import re
import sys

import pytest

from _repo import ROOT, needs_repo

pytestmark = needs_repo


@pytest.fixture(scope="module")
def changes():
    path = ROOT / "python" / "scripts" / "ci" / "changes.py"
    spec = importlib.util.spec_from_file_location("ci_changes", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["ci_changes"] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def jobs(outputs: dict[str, str]) -> str:
    """The outputs that are true, with the `test` matrix's engines as
    `polars`, `snowflake` and `spark`, sorted: what a row of `SINGLE` records."""
    on = {k for k, v in outputs.items() if v == "true"}
    m = json.loads(outputs["matrix"])
    on |= {"polars", "snowflake"} & set(m["backends"])
    if any(i["backends"] == "spark" for i in m.get("include", [])):
        on.add("spark")
    return " ".join(sorted(on))


#: What a change to the dependencies or CI's shared actions runs: every job
#: but the Lean ones.
_SETUP_CHANGE = (
    "action bench code dbt dbtreplay evidence noduckdb notebooks polars polarsreplay python"
    " replay snowflake spark template"
)

#: A pull request into main that changes one file -> the jobs it runs. One
#: file for each outcome among the repository's files, and the Lean
#: packages' configuration.
SINGLE = [
    (".claude/skills/add-function/SKILL.md", "ledger"),
    (".github/ISSUE_TEMPLATE/audit.yml", "code polars spark"),
    (".github/actions/build-checker/action.yml", "code polars spark"),
    (
        ".github/actions/checker/action.yml",
        _SETUP_CHANGE,
    ),
    (
        ".github/actions/setup-lean/action.yml",
        "code floats lowerings polars proofs snowflake spark",
    ),
    (
        ".github/actions/setup-uv/action.yml",
        _SETUP_CHANGE,
    ),
    (
        ".github/workflows/ci.yml",
        " ".join(sorted([*_SETUP_CHANGE.split(), "floats", "lowerings", "proofs"])),
    ),
    (".pre-commit-hooks.yaml", "action code polars spark"),
    (".python-version", "code noduckdb polars python spark"),
    ("Main.lean", "code polars proofs snowflake spark"),
    ("README.md", "code"),
    (
        "SubstraitLean/ContractCheck.lean",
        "code polars proofs snowflake spark",
    ),
    (
        "analysis/Sverify/Analysis/Contracts.lean",
        "code floats lowerings polars proofs snowflake spark",
    ),
    (
        "analysis/lake-manifest.json",
        "code floats polars proofs snowflake spark",
    ),
    (
        "analysis/lakefile.toml",
        "code floats polars proofs snowflake spark",
    ),
    ("dbt/.gitignore", "code dbt dbtreplay"),
    ("docs/comparison.md", "ledger"),
    ("docs/decisions.md", "code"),
    ("docs/development.md", "code"),
    ("docs/how-to-dbt.md", "code dbt"),
    ("docs/notebooks/01_duplicate_payments.py", "code notebooks"),
    ("docs/notebooks/08_dbt.py", "code dbt notebooks"),
    ("docs/proofs.md", "code"),
    ("docs/review-guide.md", "code proofs"),
    ("docs/templates/engine/outside/lakefile.lean", "code polars spark"),
    ("docs/templates/pipelines/README.md", "code template"),
    ("docs/theorems/README.md", "code"),
    ("docs/trusted-base.md", "code proofs"),
    ("docs/upstream/README.md", "ledger"),
    ("engines/README.md", "ledger"),
    ("engines/case-differences.json", "ledger"),
    ("engines/duckdb/LICENSE", "code polars spark"),
    ("engines/duckdb/pyproject.toml", "code noduckdb polars python spark"),
    ("engines/duckdb/replay/benchmarks.json", "code polars replay spark"),
    (
        "engines/duckdb/src/sverify_duckdb/__init__.py",
        "code noduckdb polars python spark",
    ),
    ("engines/polars/LICENSE", "code polars"),
    (
        "engines/polars/Sverify/Polars.lean",
        "code polars proofs snowflake spark",
    ),
    (
        "engines/polars/lake-manifest.json",
        "code polars proofs snowflake spark",
    ),
    ("engines/polars/replay/README.md", "ledger polarsreplay"),
    ("engines/polars/replay/expr__test_exprs.json", "ledger polarsreplay"),
    ("engines/duckdb/replay/aggregate.json", "ledger replay"),
    ("engines/duckdb/src/sverify_duckdb/declared.py", "code noduckdb polars python replay spark"),
    ("engines/polars/pyproject.toml", "code noduckdb polars python spark"),
    (
        "engines/polars/src/sverify_polars/__init__.py",
        "code noduckdb polars polarsreplay python spark",
    ),
    (
        "engines/polars/src/sverify_polars/engine.py",
        "code noduckdb polars polarsreplay python spark",
    ),
    (
        "engines/polars/tests/test_probe_polars.py",
        "code polars",
    ),
    ("engines/spark/LICENSE", "code spark"),
    ("engines/spark/Sverify/Spark.lean", "code proofs snowflake spark"),
    ("engines/spark/facts/spark-calendar-range.json", "ledger"),
    ("engines/spark/pyproject.toml", "code noduckdb python spark"),
    ("engines/spark/replay/LICENSE-spark", "evidence ledger"),
    (
        "engines/spark/src/sverify_spark/__init__.py",
        "code noduckdb python spark",
    ),
    (
        "engines/substrait/lakefile.toml",
        "code polars proofs snowflake spark",
    ),
    ("float-bounds/FloatBounds.lean", "code floats polars spark"),
    ("float-bounds/lakefile.toml", "code floats polars spark"),
    (
        "frontend/Sverify/Frontend.lean",
        "code polars proofs snowflake spark",
    ),
    (
        "frontend/lake-manifest.json",
        "code polars proofs snowflake spark",
    ),
    ("frontend/lakefile.toml", "code polars proofs snowflake spark"),
    ("lean-toolchain", "code floats lowerings polars proofs snowflake spark"),
    ("engines/spark/Sverify/Spark/LoweringOn/Bits.lean", "code lowerings proofs snowflake spark"),
    ("python/scripts/lean/RegenLift.lean", "code polars spark"),
    ("python/scripts/lean/RegenLoweringSpark.lean", "code lowerings polars spark"),
    ("python/scripts/lean/checker_speed.py", "code polars proofs spark"),
    ("python/scripts/lean/check_source_hashes.sh", "code polars proofs spark"),
    ("python/scripts/lean/packages.py", "code lowerings polars proofs snowflake spark"),
    (
        "python/src/sverify/__init__.py",
        "code noduckdb polars spark",
    ),
    (
        "python/src/sverify/cli/__init__.py",
        "action code noduckdb polars spark",
    ),
    (
        "python/src/sverify/engine.py",
        "code noduckdb polars spark",
    ),
    ("python/src/sverify/io/__init__.py", "code noduckdb polars spark"),
    ("engines/snowflake/src/sverify_snowflake/dialect.py", "code noduckdb python snowflake"),
    ("python/src/sverify/sql_lift/core.py", "code noduckdb polars replay snowflake spark"),
    ("python/tests/_arrow_store.py", "code polars spark"),
    ("python/tests/ibis_replay/LICENSE-ibis", "code evidence polars spark"),
    ("python/tests/spark_session.py", "code spark"),
    ("python/tests/test_no_duckdb.py", "code noduckdb polars spark"),
    ("python/scripts/ci/engine_free_reports.py", "code noduckdb polars spark"),
    ("python/tests/test_sql_snowflake.py", "code snowflake"),
    ("python/src/sverify/sql/__init__.py", "code noduckdb polars snowflake spark"),
    (".github/actions/snowflake-manifest/action.yml", "code snowflake"),
    ("engines/snowflake/Sverify/Snowflake/Tables.lean", "code proofs snowflake"),
    ("python/tools/sverify_dev/__init__.py", "code polars spark"),
    ("python/tools/sverify_dev/bench.py", "bench code polars spark"),
    (
        "python/tools/sverify_dev/ibis_replay.py",
        "code evidence polars spark",
    ),
    ("python/tools/sverify_dev/polars_tests.py", "code polars polarsreplay spark"),
    ("python/tools/sverify_dev/probe_polars.py", "code polars"),
    ("python/tools/sverify_dev/slt.py", "code polars replay spark"),
    ("python/tools/sverify_dev/lift.py", "code polars replay spark"),
    ("python/tools/sverify_dev/_git.py", "code polars polarsreplay replay spark"),
    ("catalogue/backend_semantics.py", "code notebooks"),
    ("dbt/examples/shop/dbt_project.yml", "action code dbt dbtreplay"),
    ("python/scripts/ci/dbt_replay_crashed.py", "code dbt dbtreplay"),
    ("tests/contracts/int_division.json", "code polars proofs snowflake spark"),
    (
        "python/tools/sverify_dev/trusted_base.py",
        "code polars proofs spark",
    ),
    ("tests/checker-speed/requests.jsonl.gz", "code polars proofs spark"),
    (
        "uv.lock",
        _SETUP_CHANGE,
    ),
]


@pytest.mark.parametrize(("path", "expected"), SINGLE)
def test_one_file(changes, path, expected):
    assert (ROOT / path).exists(), path
    assert jobs(changes.outputs("pull_request", "main", "feature", [path])) == expected


def test_docs_and_ledgers_run_no_code(changes):
    files = ["docs/upstream/README.md", "engines/README.md"]
    out = changes.outputs("pull_request", "main", "feature", files)
    assert out["code"] == "false"
    assert out["ledger"] == "true"


def test_a_docs_only_change_runs_the_ledger_job(changes):
    """The tests that walk every docs page (links, retired phrases) are in the
    `ledger` job, so a docs-only pull request or batch runs them (V37)."""
    out = changes.outputs("pull_request", "main", "batch/1220-000000-1", ["docs/comparison.md"])
    assert (out["code"], out["ledger"]) == ("false", "true")


def test_a_page_a_test_reads_is_code(changes):
    assert changes.tests_read("docs/theorems/README.md")  # test_readme.py globs the folder
    assert changes.tests_read("docs/development.md")
    assert changes.tests_read("docs/proofs.md")  # test_proof_map.py
    assert changes.tests_read("README.md")
    assert not changes.tests_read("docs/comparison.md")
    assert not changes.tests_read(".claude/skills/add-function/SKILL.md")


def test_the_ledger_tests_exist():
    import _suite

    assert all((ROOT / path).is_file() for path in _suite.LEDGER), _suite.LEDGER


def test_every_backend_has_its_poe_task(changes):
    """`_backends.py` is the one list of backends: `_suite.py`'s marks, the
    `test` matrix and the `test-<backend>` poe tasks it runs."""
    import tomllib

    import _backends
    import _suite

    tasks = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["poe"]
    names = {t for group in tasks["groups"].values() for t in group["tasks"]}
    # One table: the suite's marks and the routing read the same one.
    assert _suite.BACKENDS is _backends.BACKENDS
    assert changes.ci_tests() == _backends.CI_TESTS
    for backend in _backends.BACKENDS:
        assert f"test-{backend}" in names, backend
    m = json.loads(changes.matrix())
    jobs = set(m["backends"]) | {i["backends"] for i in m["include"]}
    assert jobs == {job for job, _ in _backends.CI_TESTS}


def test_the_lean_caches_key_on_the_lean_inputs(changes):
    """One definition of a Lean input (#3563): the routing's `LEAN`, which
    both caches hash through `--lean-hash`."""
    inputs = changes.lean_inputs()
    assert "lean-toolchain" in inputs and "Main.lean" in inputs
    assert all(changes.area_of(f, "lean") for f in inputs)
    assert not any(f.startswith(("float-bounds/", "python/", ".lake/")) for f in inputs)
    action = ".github/actions/build-checker/action.yml"
    assert changes.lean_hash([action]) != changes.lean_hash()
    for name in ("build-checker", "setup-lean", "snowflake-manifest"):
        text = (ROOT / ".github" / "actions" / name / "action.yml").read_text(encoding="utf-8")
        assert "changes.py --lean-hash" in text and "*.lean" not in text, name
    assert f"--lean-hash {action}" in (ROOT / action).read_text(encoding="utf-8")


def test_lean_reads_only_lean_inputs(changes):
    """A file a Lean source embeds is a Lean input: it keys the Lean caches and
    starts `lean`, which a change to it can fail (#4360)."""
    embedded = {
        (lean.parent / m[1]).resolve().relative_to(ROOT).as_posix()
        for lean in map(ROOT.joinpath, changes.lean_inputs())
        if lean.suffix == ".lean"
        for m in re.finditer(r'include_str\s+"([^"]+)"', lean.read_text(encoding="utf-8"))
    }
    assert embedded
    assert all(changes.area_of(f, "lean") for f in embedded), embedded


def test_a_release_branch_counts_as_main(changes):
    out = changes.outputs("pull_request", "release/1.0", "feature", ["README.md"])
    assert jobs(out) == jobs(changes.outputs("pull_request", "main", "batch/1", ["README.md"]))


def test_the_snowflake_job_fails_without_its_checker():
    """Tests skip without Snowflake's checker, which must not read as a pass."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "SVERIFY_REQUIRE_SNOWFLAKE: ${{ matrix.backends == 'snowflake' && '1' || '' }}" in text


def test_no_lean_cache_overwrites_the_runs_checker():
    """`test (snowflake)` downloads the run's checker, then may restore main's lake cache, which holds
    main's: a merge batch tested with that one (#7078)."""
    action = (ROOT / ".github/actions/checker/action.yml").read_text("utf-8")
    assert "path: ${{ runner.temp }}/run-checker" in action
    assert 'bin="$RUNNER_TEMP/run-checker/substrait-check"' in action
    assert ".lake/" not in action


def test_a_merge_batch_runs_every_gate(changes):
    out = changes.outputs("pull_request", "main", "batch/1211", ["README.md"])
    assert jobs(out) == (
        "action batch bench code dbt dbtreplay evidence noduckdb notebooks polarsreplay python"
        " replay snowflake template"
    )


def test_batch_gated_jobs_wait_for_the_batch(changes):
    """A job the merge batch gates runs on another pull request only when its
    own inputs change: a change to the package's code leaves it to the batch."""
    gated = {name for name, job in changes.JOBS.items() if getattr(job, "batch", False)}
    path = ["python/src/sverify/engine.py"]
    feature = changes.outputs("pull_request", "main", "feature", path)
    batch = changes.outputs("pull_request", "main", "batch/1211", path)
    assert gated <= set(jobs(batch).split())
    assert gated & set(jobs(feature).split()) == {"noduckdb"}


def test_a_stacked_pull_request_runs_static_only(changes):
    out = changes.outputs("pull_request", "claude/base", "feature", ["python/src/sverify/api.py"])
    assert out == {
        "ledger": "false",
        "upstack": "true",
        "code": "false",
        "floats": "false",
        "lowerings": "false",
    }


def test_main_runs_everything_unless_tested(changes):
    out = changes.outputs("push", "", "", [])
    assert set(changes.FLAGS) <= {k for k, v in out.items() if v == "true"}
    assert jobs(out).endswith("polars polarsreplay proofs python replay snowflake spark template")
    tested = changes.outputs("push", "", "", [], tested=True)
    assert jobs(tested) == ""
    assert tested["matrix"] == '{"backends":["duckdb"]}'


def test_float_bounds_reads_the_core_it_imports(changes):
    deps = changes.float_deps()
    assert deps and all(d.startswith(("core/", "analysis/")) for d in deps)


def test_the_lowerings_job_reads_the_generator_and_every_engine_it_writes(changes):
    """#5629: the generator changed and Spark's committed entries did not. A build
    checks the entries it is given, so only the search shows such a difference."""
    deps = changes.lowering_deps()
    assert "engines/Sverify/Engines/LoweringSearch.lean" in deps
    scripts = (ROOT / "python" / "scripts" / "lean").glob("RegenLowering*.lean")
    written = {re.findall(r'^  writing "([^"]+)"', f.read_text(), re.M)[0] for f in scripts}
    assert len(written) == 3
    for folder in written:
        assert changes.area_of(f"{folder}/Bits.lean", "lowerings"), folder
        assert any(d.startswith(folder.rsplit("/", 1)[0] + "/") for d in deps), folder
    assert not any("/LoweringOn/" in d for d in deps)


def test_cli_prints_outputs(changes, capsys):
    assert changes.main(["--head-ref", "feature"], ["README.md\n"]) == 0
    printed = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert jobs(printed) == "code"
    assert changes.main(["--cache-inputs"], ["README.md\n"]) == 1
    assert changes.main(["--cache-inputs"], ["core/lakefile.toml\n"]) == 0


@pytest.mark.parametrize(
    "files",
    [
        ["float-bounds/FloatBounds.lean", "float-bounds/lakefile.toml"],
        ["python/scripts/lean/RegenLift.lean"],
        ["docs/templates/engine/outside/lakefile.lean"],
    ],
)
def test_lean_inputs_leave_out_float_bounds_python_and_docs(changes, files):
    assert changes.outputs("pull_request", "main", "feature", files)["proofs"] == "false"


def test_the_root_libraries_src_dirs_are_lean_inputs(changes):
    """A library of the root package with a `srcDir` of its own (the engine
    template's examples) is built by `lean`."""
    lakefile = (ROOT / "lakefile.lean").read_text(encoding="utf-8")
    libs = re.findall(r'lean_lib (\w+) where\s+srcDir := "([^"]+)"', lakefile)
    assert libs
    for name, src_dir in libs:
        sources = sorted((ROOT / src_dir / name).rglob("*.lean"))
        assert sources, name
        for f in sources:
            path = f.relative_to(ROOT).as_posix()
            assert changes.outputs("pull_request", "main", "feature", [path])["proofs"] == "true"


@pytest.mark.parametrize(
    "path",
    [
        "frontend/lakefile.toml",
        "frontend/lake-manifest.json",
        "engines/substrait/lakefile.toml",
        "engines/duckdb/lake-manifest.json",
        "engines/spark/lean-toolchain",
    ],
)
def test_every_package_configuration_is_a_lean_input(changes, path):
    assert changes.outputs("pull_request", "main", "feature", [path])["proofs"] == "true"


@pytest.mark.parametrize(
    "path",
    [
        ".github/actions/setup-lean/action.yml",
        ".github/actions/build-checker/action.yml",
        "python/scripts/lean/packages.py",
    ],
)
def test_a_new_cache_definition_warms_main_caches(changes, path):
    """A changed cache path or key starts the cache afresh, so main's push must build it."""
    assert changes.cache_inputs([path]) == [path]


def test_float_bounds_still_warms_main_caches(changes):
    assert changes.cache_inputs(["float-bounds/FloatBounds.lean", "README.md"]) == [
        "float-bounds/FloatBounds.lean"
    ]


@pytest.mark.parametrize("path", ["frontend/Sverify/Frontend/Parse.lean", "Main.lean"])
def test_dbt_reads_every_lean_input_in_the_batch(changes, path):
    assert changes.outputs("pull_request", "main", "feature", [path])["dbt"] == "false"
    assert changes.outputs("pull_request", "main", "batch/1211", [path])["dbt"] == "true"
