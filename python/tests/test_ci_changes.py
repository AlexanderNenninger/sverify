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
    `polars` and `spark`, sorted: what a row of `SINGLE` records."""
    on = {k for k, v in outputs.items() if v == "true"}
    m = json.loads(outputs["matrix"])
    if "polars snowflake" in m["backends"]:
        on.add("polars")
    if any(i["backends"] == "spark" for i in m.get("include", [])):
        on.add("spark")
    return " ".join(sorted(on))


#: A pull request into main that changes one file -> the jobs it runs. One
#: file for each outcome among the repository's files, and the Lean
#: packages' configuration.
SINGLE = [
    (".claude/skills/add-function/SKILL.md", ""),
    (".github/ISSUE_TEMPLATE/audit.yml", "code notebooks polars replay spark"),
    (".github/actions/build-checker/action.yml", "code notebooks polars replay spark"),
    (
        ".github/actions/checker/action.yml",
        "action code dbt evidence noduckdb notebooks polars python replay spark",
    ),
    (".github/actions/setup-lean/action.yml", "code floats notebooks polars proofs replay spark"),
    (
        ".github/actions/setup-uv/action.yml",
        "action code dbt evidence noduckdb notebooks polars python replay spark",
    ),
    (
        ".github/workflows/ci.yml",
        "action code dbt dbtreplay evidence floats noduckdb notebooks polars python replay spark",
    ),
    (".pre-commit-hooks.yaml", "action code notebooks polars replay spark"),
    (".python-version", "code noduckdb notebooks polars python replay spark"),
    ("Main.lean", "code dbt dbtreplay evidence notebooks polars proofs replay spark"),
    ("README.md", "code"),
    (
        "SubstraitLean/ContractCheck.lean",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    (
        "analysis/Sverify/Analysis/Contracts.lean",
        "code dbt dbtreplay evidence floats notebooks polars proofs replay spark",
    ),
    (
        "analysis/lake-manifest.json",
        "code dbt dbtreplay evidence floats notebooks polars proofs replay spark",
    ),
    (
        "analysis/lakefile.toml",
        "code dbt dbtreplay evidence floats notebooks polars proofs replay spark",
    ),
    ("dbt/.gitignore", "code dbt dbtreplay"),
    ("docs/comparison.md", ""),
    ("docs/decisions.md", "code"),
    ("docs/development.md", "code"),
    ("docs/how-to-dbt.md", "code dbt"),
    ("docs/notebooks/01_duplicate_payments.py", "code notebooks"),
    ("docs/notebooks/08_dbt.py", "code dbt notebooks"),
    ("docs/proofs.md", "code"),
    ("docs/review-guide.md", "code proofs"),
    ("docs/templates/engine/outside/lakefile.lean", "code notebooks polars replay spark"),
    ("docs/theorems/README.md", "code"),
    ("docs/trusted-base.md", "code proofs"),
    ("docs/upstream/README.md", "ledger"),
    ("engines/README.md", "dbt ledger"),
    ("engines/case-differences.json", "dbt ledger"),
    ("engines/duckdb/LICENSE", "code dbt notebooks polars replay spark"),
    ("engines/duckdb/pyproject.toml", "code dbt noduckdb notebooks polars python replay spark"),
    ("engines/duckdb/replay/benchmarks.json", "code dbt notebooks polars replay spark"),
    (
        "engines/duckdb/src/sverify_duckdb/__init__.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars python replay spark",
    ),
    ("engines/polars/LICENSE", "code dbt notebooks polars replay"),
    (
        "engines/polars/Sverify/Polars.lean",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    (
        "engines/polars/lake-manifest.json",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    ("engines/polars/pyproject.toml", "code dbt noduckdb notebooks polars python replay spark"),
    (
        "engines/polars/src/sverify_polars/__init__.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars python replay spark",
    ),
    (
        "engines/polars/src/sverify_polars/engine.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars python replay spark",
    ),
    (
        "engines/polars/tests/test_probe_polars.py",
        "code dbt noduckdb notebooks polars python replay",
    ),
    ("engines/spark/LICENSE", "code dbt notebooks spark"),
    ("engines/spark/Sverify/Spark.lean", "code dbt dbtreplay evidence notebooks proofs spark"),
    ("engines/spark/facts/spark-calendar-range.json", "dbt ledger"),
    ("engines/spark/pyproject.toml", "code dbt noduckdb notebooks python spark"),
    ("engines/spark/replay/LICENSE-spark", "dbt evidence ledger"),
    (
        "engines/spark/src/sverify_spark/__init__.py",
        "code dbt dbtreplay evidence noduckdb notebooks python spark",
    ),
    (
        "engines/substrait/lakefile.toml",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    ("float-bounds/FloatBounds.lean", "code floats notebooks polars replay spark"),
    ("float-bounds/lakefile.toml", "code floats notebooks polars replay spark"),
    (
        "frontend/Sverify/Frontend.lean",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    (
        "frontend/lake-manifest.json",
        "code dbt dbtreplay evidence notebooks polars proofs replay spark",
    ),
    ("frontend/lakefile.toml", "code dbt dbtreplay evidence notebooks polars proofs replay spark"),
    ("lean-toolchain", "code dbt dbtreplay evidence floats notebooks polars proofs replay spark"),
    ("python/scripts/lean/RegenLift.lean", "code dbt notebooks polars replay spark"),
    ("python/scripts/lean/checker_speed.py", "code dbt notebooks polars proofs replay spark"),
    ("python/scripts/lean/packages.py", "code dbt notebooks polars proofs replay spark"),
    (
        "python/src/sverify/__init__.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars replay spark",
    ),
    (
        "python/src/sverify/cli/__init__.py",
        "action code dbt noduckdb notebooks polars replay spark",
    ),
    (
        "python/src/sverify/engine.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars replay spark",
    ),
    ("python/src/sverify/io/__init__.py", "code dbt noduckdb notebooks polars spark"),
    (
        "python/src/sverify/sql/snowflake.py",
        "code dbt dbtreplay evidence noduckdb notebooks polars",
    ),
    ("python/tests/_arrow_store.py", "code dbt noduckdb polars python spark"),
    ("python/tests/ibis_replay/LICENSE-ibis", "code dbt evidence noduckdb polars python spark"),
    ("python/tests/spark_session.py", "code dbt noduckdb python spark"),
    ("python/tests/test_sql_snowflake.py", "code dbt noduckdb polars python"),
    ("python/tools/sverify_dev/__init__.py", "code dbt noduckdb polars python replay spark"),
    (
        "python/tools/sverify_dev/ibis_replay.py",
        "code dbt evidence noduckdb polars python replay spark",
    ),
    ("python/tools/sverify_dev/probe_polars.py", "code dbt noduckdb polars python replay"),
    (
        "python/tools/sverify_dev/trusted_base.py",
        "code dbt noduckdb polars proofs python replay spark",
    ),
    ("tests/checker-speed/requests.jsonl.gz", "code notebooks polars proofs replay spark"),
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
    for name in ("build-checker", "setup-lean"):
        text = (ROOT / ".github" / "actions" / name / "action.yml").read_text(encoding="utf-8")
        assert "changes.py --lean-hash" in text and "*.lean" not in text, name
    assert f"--lean-hash {action}" in (ROOT / action).read_text(encoding="utf-8")


def test_a_merge_batch_runs_every_gate(changes):
    out = changes.outputs("pull_request", "main", "batch/1211", ["README.md"])
    assert jobs(out) == "action batch code dbtreplay evidence noduckdb python"


def test_a_stacked_pull_request_runs_static_only(changes):
    out = changes.outputs("pull_request", "claude/base", "feature", ["python/src/sverify/api.py"])
    assert out == {
        "ledger": "false",
        "upstack": "true",
        "code": "false",
        "floats": "false",
    }


def test_main_runs_everything_unless_tested(changes):
    out = changes.outputs("push", "", "", [])
    assert set(changes.FLAGS) <= {k for k, v in out.items() if v == "true"}
    assert jobs(out).endswith("polars proofs python replay spark")
    tested = changes.outputs("push", "", "", [], tested=True)
    assert jobs(tested) == ""
    assert tested["matrix"] == '{"backends":["duckdb"]}'


def test_float_bounds_reads_the_core_it_imports(changes):
    deps = changes.float_deps()
    assert deps and all(d.startswith(("core/", "analysis/")) for d in deps)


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
def test_dbt_reads_every_lean_input(changes, path):
    assert changes.outputs("pull_request", "main", "feature", [path])["dbt"] == "true"
