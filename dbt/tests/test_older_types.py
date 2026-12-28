"""A model that reads, directly or through others, a table dbt does not make anew from its
SELECT keeps its tests in the build: the table may have older column types (#6481)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

import sverify_dbt

if TYPE_CHECKING:
    from pathlib import Path

    from sverify_dbt.result import CheckResult

V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
NOTE = "does not make that table anew"
CONTRACT = {"materialized": "table", "contract": {"enforced": True}}
BIGINT = {"id": {"name": "id", "data_type": "bigint"}}


def _check(
    root: Path,
    models: list[tuple[str, dict[str, Any]]],
    *,
    adapter: str = "duckdb",
    overrides: tuple[str, ...] = (),
) -> CheckResult:
    """The check of a chain of models over one source, each reading the one before it. Each
    has a `not_null` test, of its `severity` (None: no test), which follows from the
    source's. A model's `sql` has `{table}` for what it reads."""
    src = "source.shop.raw.o"
    nodes: dict[str, Any] = {}

    def add_test(on: str, name: str, severity: str) -> None:
        nodes[f"test.shop.{name}"] = {
            "resource_type": "test",
            "name": name,
            "original_file_path": "m.yml",
            "attached_node": on,
            "column_name": "id",
            "depends_on": {"nodes": [on], "macros": ["macro.dbt.test_not_null"]},
            "test_metadata": {"name": "not_null", "namespace": None, "kwargs": {}},
            "config": {"severity": severity},
        }

    add_test(src, "source", "error")
    reads, table = src, "o"
    for name, node in models:
        uid = f"model.shop.{name}"
        config = {k: v for k, v in node.items() if k not in ("columns", "severity", "sql")}
        # dbt inlines an ephemeral model, so its reader's SQL names what it reads.
        ephemeral = config.get("materialized") == "ephemeral"
        nodes[uid] = {
            "resource_type": "model",
            "name": name,
            "original_file_path": f"{name}.sql",
            "relation_name": None if ephemeral else name,
            "compiled_code": node.get("sql", "select id from {table}").format(table=table),
            "depends_on": {"nodes": [reads]},
            "config": config,
            "columns": node.get("columns", {}),
        }
        if severity := node.get("severity", "error"):
            add_test(uid, f"{name}_id", severity)
        reads, table = uid, table if ephemeral else name
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": adapter, "project_name": "shop"},
        "nodes": nodes,
        "sources": {
            src: {
                "resource_type": "source",
                "name": "o",
                "source_name": "raw",
                "relation_name": "o",
                "columns": {"id": {"data_type": "bigint"}},
            }
        },
        "macros": {
            f"macro.shop.materialization_{kind}_default": {
                "name": f"materialization_{kind}_default",
                "package_name": "shop",
            }
            for kind in overrides
        },
    }
    (root / "target").mkdir()
    (root / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = sverify_dbt.check(root, counterexamples=0)
    assert all(m.refused is None for m in result.models), str(result)
    return result


def _skippable(result: CheckResult) -> list[str | None]:
    return [t.name for t in result.skippable]


def _marked(result: CheckResult, name: str) -> bool:
    return any(NOTE in n for n in result[name].notes)


UP_V1 = """\
{{ config(materialized='incremental', on_schema_change='append_new_columns') }}
select id, amount from {{ ref('s') }}
{% if is_incremental() %} where id > (select max(id) from {{ this }}) {% endif %}
"""
UP_V2 = UP_V1.replace("id, amount", "id, cast(amount as integer) as amount")


def test_no_test_that_fails_in_the_build_is_skippable(make_project) -> None:
    """The issue's example with dbt: the incremental run keeps the `DECIMAL(10,2)` column,
    whose 1.20 and 1.40 are both 1 in `down`, and in `last`, which reads `down`."""
    from conftest import dbt

    root = make_project(
        {
            "seeds/s.csv": "id,amount\n1,1.20\n2,1.40\n",
            "seeds/_s.yml": """\
            version: 2
            seeds:
              - name: s
                config: {column_types: {id: bigint, amount: "decimal(10,2)"}}
                columns:
                  - {name: id, data_type: bigint}
                  - {name: amount, data_type: "decimal(10,2)"}
            """,
            "models/up.sql": UP_V1,
            "models/down.sql": (
                "select id, cast(amount as integer) as a, amount from {{ ref('up') }}\n"
            ),
            "models/last.sql": "select cast(amount as integer) as b from {{ ref('down') }}\n",
            "models/_m.yml": """\
            version: 2
            models:
              - name: up
                columns: [{name: amount, data_tests: [unique, not_null]}]
              - name: down
                columns:
                  - {name: a, data_tests: [{unique: {config: {severity: warn}}}]}
                  - {name: amount, data_tests: [unique, not_null]}
              - name: last
                columns: [{name: b, data_tests: [unique]}]
            """,
        }
    )
    dbt(root, "build", "--exclude", "test_type:data")
    (root / "models" / "up.sql").write_text(UP_V2)
    dbt(root, "compile", "--full-refresh")
    result = sverify_dbt.check(root, counterexamples=0)
    proved = {t.name for t in result.proved_tests}
    assert {"unique_down_a", "unique_last_b"} <= proved, str(result)

    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.name: str(r.status) for r in run.result.results}
    failed = {n for n, s in status.items() if s in ("fail", "warn")}
    assert failed == {"unique_down_a", "unique_last_b"}, status
    assert not failed & set(_skippable(result)), str(result)
    for name in ("down", "last"):
        [note] = [n for n in result[name].notes if NOTE in n]
        assert "it reads ref('up'), " in note


@pytest.mark.parametrize("kind", ["table", "view", None])
def test_the_readers_of_a_table_or_view_keep_their_skips(tmp_path: Path, kind: str | None) -> None:
    """None is dbt's default, a view."""
    result = _check(tmp_path, [("up", {"materialized": kind}), ("down", {"materialized": "table"})])
    assert _skippable(result) == ["up_id", "down_id"]
    assert not _marked(result, "down")


@pytest.mark.parametrize(
    ("up", "overrides"),
    [
        ({"materialized": "incremental"}, ()),
        ({"materialized": "incremental", "on_schema_change": "sync_all_columns"}, ()),
        (CONTRACT | {"materialized": "incremental", "columns": BIGINT}, ()),
        ({"materialized": "table"}, ("table",)),
        (CONTRACT | {"columns": BIGINT}, ("table",)),
        ({"materialized": "view"}, ("view",)),
        ({"materialized": None}, ("view",)),
        ({"materialized": "materialized_view"}, ()),
        ({"materialized": "made_up"}, ()),
        ({"materialized": ""}, ()),
    ],
)
@pytest.mark.parametrize("between", [None, "view", "table", "ephemeral"])
def test_the_readers_of_another_materialization_run_their_tests(
    tmp_path: Path, up: dict[str, Any], overrides: tuple[str, ...], between: str | None
) -> None:
    middle = [("mid", {"materialized": between})] if between else []
    down = {"materialized": "table" if "view" in overrides else "view"}
    result = _check(tmp_path, [("up", up), *middle, ("down", down)], overrides=overrides)
    assert [t.status for t in result["down"].tests] == ["proved"]
    assert _skippable(result) == []
    assert _marked(result, "down")
    assert between in (None, "ephemeral") or _marked(result, "mid")


INCREMENTAL = ("up", {"materialized": "incremental"})
LAST = ("down", {"materialized": "view"})


def test_an_enforced_contract_on_a_table_ends_the_mark(tmp_path: Path) -> None:
    """dbt creates the table with the contract's types. Its own tests still run."""
    result = _check(tmp_path, [INCREMENTAL, ("mid", CONTRACT | {"columns": BIGINT}), LAST])
    assert result["mid"].contract == []
    assert _marked(result, "mid") and not _marked(result, "down")
    assert "An enforced contract" in str(result)
    assert _skippable(result) == ["down_id"]


@pytest.mark.parametrize(
    ("mid", "overrides"),
    [
        (CONTRACT | {"materialized": "view", "columns": BIGINT}, ()),
        (CONTRACT | {"columns": BIGINT}, ("table",)),
        (CONTRACT | {"contract": {"enforced": False}, "columns": BIGINT}, ()),
        (CONTRACT | {"columns": {}}, ()),
        (CONTRACT | {"columns": {"id": {"name": "id", "data_type": None}}}, ()),
        (CONTRACT | {"columns": {"id": {"name": "id", "data_type": "integer"}}}, ()),
    ],
    ids=["view", "overridden", "not-enforced", "no-columns", "null-type", "another-type"],
)
def test_another_contract_does_not_end_the_mark(
    tmp_path: Path, mid: dict[str, Any], overrides: tuple[str, ...]
) -> None:
    result = _check(tmp_path, [INCREMENTAL, ("mid", mid), LAST], overrides=overrides)
    assert [t.status for t in result["down"].tests] == ["proved"]
    assert _skippable(result) == []


def test_a_contract_on_spark_does_not_end_the_mark(tmp_path: Path) -> None:
    """Nothing recorded says that dbt creates the table with the contract's types there."""
    pytest.importorskip("sverify_spark")
    mid = ("mid", CONTRACT | {"columns": BIGINT})
    result = _check(tmp_path, [INCREMENTAL, mid, LAST], adapter="spark")
    assert "An enforced contract" not in str(result)
    assert [t.status for t in result["down"].tests] == ["proved"]
    assert _skippable(result) == []


@pytest.mark.parametrize(("up", "skipped"), [("table", True), ("incremental", False)])
def test_a_key_beside_a_sum_runs_in_a_marked_model(tmp_path: Path, up: str, skipped: bool) -> None:
    """The proof of the key doesn't need the sum to fit (#6353), but it needs the types."""
    sql = "select id, sum(id) as s from {table} group by id"
    result = _check(tmp_path, [("up", {"materialized": up}), ("mid", {"sql": sql}), LAST])
    assert result["mid"].assumed
    assert [(t.status, t.skippable) for t in result["mid"].tests] == [("proved", skipped)]
    assert _marked(result, "mid") is not skipped
    assert ("down_id" in _skippable(result)) is skipped


def test_a_marked_proof_is_no_precondition_downstream(tmp_path: Path) -> None:
    """A `warn` test lets the build go on, and dbt runs none for a view's constraint."""
    warn = {"materialized": "view", "severity": "warn"}
    constraint = CONTRACT | {
        "materialized": "view",
        "severity": None,
        "columns": {"id": BIGINT["id"] | {"constraints": [{"type": "not_null"}]}},
    }
    for i, mid in enumerate((warn, constraint)):
        for up, down in (("incremental", "not_proved"), ("table", "proved")):
            root = tmp_path / f"{i}{up}"
            root.mkdir()
            result = _check(root, [("up", {"materialized": up}), ("mid", mid), LAST])
            m = result["mid"]
            assert [t.status for t in m.tests + m.constraints] == ["proved"]
            assert [t.status for t in result["down"].tests] == [down], str(result)
