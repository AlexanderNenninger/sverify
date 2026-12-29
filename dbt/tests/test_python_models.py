"""A Python model gets dbt's connection, and its code isn't read, so it counts as a hook: a
proved test is skippable only where the model runs after it (ruling 652, #6525, #4036)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import sverify_dbt
from test_older_types import BIGINT, CONTRACT, LAST, NOTE, _check, _marked, _skippable, _writer

WHY = "the project has Python models (listed at the end)"
PYTHON = _writer("model", "w", materialized="table") | {"language": "python"}
UP = ("up", {"materialized": "table"})
NOT_NULL = {"id": BIGINT["id"] | {"constraints": [{"type": "not_null"}]}}


def _statuses(result: Any) -> dict[str, list[str]]:
    return {m.name: [t.status for t in m.tests] for m in result.models if m.name != "w"}


@pytest.mark.parametrize("meta", [None, {"external_location": "o.parquet"}], ids=["table", "file"])
@pytest.mark.parametrize("adapter", ["duckdb", "spark"])
def test_a_python_model_keeps_every_proved_test(
    tmp_path: Path, adapter: str, meta: dict[str, Any] | None
) -> None:
    """Here it is the model of a package. Each test has this one reason."""
    if adapter == "spark":
        pytest.importorskip("sverify_spark")
        meta = None
    result = _check(tmp_path, [UP, LAST], adapter=adapter, writer=PYTHON, meta=meta)
    assert _statuses(result) == {"up": ["proved"], "down": ["proved"]}
    assert _skippable(result) == []
    for name in ("up", "down"):
        assert [WHY in n for n in result[name].notes] == [True], result[name].notes
    assert "Python models, which may change a relation after its tests ran" in str(result)
    assert str(result).count("    model.lib.w: python model\n") == 1
    [listed] = result.to_dict()["hooks"]
    assert listed == {"node": "model.lib.w", "when": "python model", "sql": ""}


def test_a_project_without_a_python_model_keeps_its_skips(tmp_path: Path) -> None:
    writer = PYTHON | {"language": "sql"}
    result = _check(tmp_path, [UP, LAST], writer=writer)
    assert _skippable(result) == ["up_id", "down_id"]
    assert result.to_dict()["hooks"] == []


def test_the_reason_replaces_the_note_on_older_types(tmp_path: Path) -> None:
    """An incremental model's readers have that note without the Python model."""
    models = [("up", {"materialized": "incremental"}), LAST]
    for writer, marked in ((None, True), (PYTHON, False)):
        root = tmp_path / str(marked)
        root.mkdir()
        result = _check(root, models, writer=writer)
        assert _marked(result, "down", NOTE) is marked
        assert _marked(result, "down", WHY) is not marked


def test_a_contract_brings_no_skip_back(tmp_path: Path) -> None:
    """dbt makes the contract's table, and the Python model may change its rows."""
    result = _check(tmp_path, [("up", CONTRACT | {"columns": BIGINT}), LAST], writer=PYTHON)
    assert _statuses(result) == {"up": ["proved"], "down": ["proved"]}
    assert _skippable(result) == []


@pytest.mark.parametrize(
    "up",
    [CONTRACT | {"columns": NOT_NULL, "severity": None}, {"severity": "warn"}],
    ids=["constraint", "warn-test"],
)
@pytest.mark.parametrize("writer", [None, PYTHON], ids=["none", "python"])
def test_what_a_reader_may_no_longer_assume(
    tmp_path: Path, up: dict[str, Any], writer: dict[str, Any] | None
) -> None:
    """A proved constraint, and a proved test that doesn't stop the build."""
    result = _check(tmp_path, [("up", {"materialized": "table"} | up), LAST], writer=writer)
    assert _statuses(result)["down"] == ["not_proved" if writer else "proved"], str(result)


_SEED = {
    "seeds/s.csv": "id\n1\n2\n",
    "seeds/_s.yml": """\
    version: 2
    seeds:
      - name: s
        config: {full_refresh: true, column_types: {id: bigint}}
        columns: [{name: id, data_tests: [not_null, unique]}]
    """,
}
#: `app.o`, which the Python model `py` writes, and its reader `m`.
_SOURCE = {
    "models/m.sql": "select id from {{ source('app', 'o') }}\n",
    "models/_m.yml": """\
    version: 2
    sources:
      - name: app
        schema: main
        tables:
          - name: o
            READS: "WHERE"
            columns: [{name: id, data_type: bigint, data_tests: [unique, not_null]}]
    models:
      - name: m
        columns: [{name: id, data_tests: [{unique: {config: {severity: warn}}}]}]
    """,
}
_FILE = _SOURCE["models/_m.yml"].replace(
    'READS: "WHERE"', 'meta: {external_location: "ROOT/o.parquet"}'
)
_TABLE = _SOURCE["models/_m.yml"].replace('READS: "WHERE"', "identifier: hidden")
#: `m` finds each `a.id` in `b`, as a test of `a` says; `py` deletes from `b` after it.
_OTHER = {
    "models/a.sql": "{{ config(materialized='table') }}\nselect id from {{ ref('s') }}\n",
    "models/b.sql": "{{ config(materialized='table') }}\nselect id from {{ ref('s') }}\n",
    "models/m.sql": (
        "select b.id as found from {{ ref('a') }} a left join {{ ref('b') }} b on a.id = b.id\n"
    ),
    "models/_m.yml": """\
    version: 2
    models:
      - name: b
        config: {contract: {enforced: true}}
        columns: [{name: id, data_type: bigint, data_tests: [not_null, unique]}]
      - name: a
        columns:
          - name: id
            data_tests: [not_null, {relationships: {to: ref('b'), field: id}}]
      - name: m
        columns: [{name: found, data_tests: [{not_null: {config: {severity: warn}}}]}]
    """,
}


@pytest.mark.parametrize(
    ("files", "first", "code", "fails"),
    [
        (
            _SOURCE | {"models/_m.yml": _FILE},
            "copy (select 1::bigint as id) to 'ROOT/o.parquet' (format parquet)",
            "copy (select 1::bigint as id from range(2)) to 'ROOT/o.parquet' (format parquet)",
            "unique_m_id",
        ),
        (
            _SOURCE | {"models/_m.yml": _TABLE},
            "create or replace table main.hidden as select 1::bigint as id",
            "create or replace table main.hidden as select 1::bigint as id from range(2)",
            "unique_m_id",
        ),
        (_OTHER, "select 1", "delete from main.b where id = 2", "not_null_m_found"),
    ],
    ids=["file", "source", "another-model"],
)
def test_no_failing_test_is_skippable(
    make_project, files: dict[str, str], first: str, code: str, fails: str
) -> None:
    """One dbt build on one thread, where the Python model runs after the tests of what it
    changes. The test that fails is proved, and dbt still runs it."""
    from conftest import dbt

    refs = "".join(f"dbt.ref('{n}'); " for n in ("a", "b") if files is _OTHER) or "dbt.ref('s'); "
    model = f"""\
    def model(dbt, session):
        dbt.config(materialized="table")
        {refs}
        session.execute("CODE").fetchall()
        return session.sql("select 1 as one")
    """
    root = make_project(_SEED | files | {"models/py.py": model})
    for path in (root / "models").iterdir():
        path.write_text(path.read_text().replace("ROOT", str(root)))
    py = root / "models" / "py.py"
    text = py.read_text()
    py.write_text(text.replace("CODE", first.replace("ROOT", str(root))))
    dbt(root, "build", "--select", "s", "+py", "--exclude", "test_type:data")
    py.write_text(text.replace("CODE", code.replace("ROOT", str(root))))
    dbt(root, "compile")
    result = sverify_dbt.check(root, counterexamples=0)
    assert fails in {t.name for t in result.proved_tests}, str(result)
    # `py` reads `a` and `b`, so it runs after their tests.
    kept = ["not_null_a_id", "not_null_b_id", "unique_b_id"] if files is _OTHER else []
    assert _skippable(result) == kept, str(result)

    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.name: str(r.status) for r in run.result.results}
    assert status[fails] == "warn", status
    assert not {"fail", "error", "skipped"} & set(status.values()), status
    assert {status[name] for name in kept} <= {"pass"}, status


def test_a_disabled_python_model_does_not_count(make_project) -> None:
    from conftest import dbt

    py = "def model(dbt, session):\n    dbt.config(enabled=False)\n    return dbt.ref('s')\n"
    yml = "version: 2\nmodels: [{name: m, columns: [{name: id, data_tests: [unique]}]}]\n"
    files = {"models/m.sql": "select id from {{ ref('s') }}\n", "models/_m.yml": yml}
    root = make_project(_SEED | files | {"models/py.py": py})
    assert _skippable(sverify_dbt.check(root, counterexamples=0)) == ["unique_m_id"]
    (root / "models" / "py.py").write_text(py.replace("False", "True"))
    dbt(root, "compile")
    assert _skippable(sverify_dbt.check(root, counterexamples=0)) == []
