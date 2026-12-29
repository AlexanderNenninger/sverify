"""A model that reads, directly or through others, a table dbt does not make anew from its
SELECT, a seed, a snapshot, or a source over a table the project builds itself, keeps its
tests in the build: the table may have older column types, or rows no test has read (#6481,
#6491, #6511)."""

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
OWN = "the project builds that table itself"
FILES = "the project may write files itself"
CONTRACT = {"materialized": "table", "contract": {"enforced": True}}
BIGINT = {"id": {"name": "id", "data_type": "bigint"}}


def _check(
    root: Path,
    models: list[tuple[str, dict[str, Any]]],
    *,
    adapter: str = "duckdb",
    overrides: tuple[str, ...] = (),
    base: str = "source",
    base_config: dict[str, Any] | None = None,
    catalog: str | None = None,
    source: str = "o",
    writer: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> CheckResult:
    """The check of a chain of models over one source, or a `base` of another kind with the
    `base_config` and the type `catalog` in catalog.json, each reading the one before it. Each
    has a `not_null` test, of its `severity` (None: no test), which follows from the
    source's. A model's `sql` has `{table}` for what it reads. The project also has the node
    `writer`, and the source's relation name is `source` and its meta `meta`."""
    src = "source.shop.raw.o" if base == "source" else f"{base}.shop.o"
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
    if writer is not None:
        nodes[f"{writer['resource_type']}.lib.w"] = {
            "name": "w",
            "original_file_path": "w.sql",
            "compiled_code": "select cast(1 as bigint) as id",
            "depends_on": {"nodes": []},
            "columns": {"id": {"data_type": "bigint"}},
            **writer,
        }
    reads, table = src, source if base == "source" else "o"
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
        "sources": {},
        "macros": {
            f"macro.shop.{name}": {"name": name, "package_name": "shop"}
            for kind in overrides
            for name in [kind if "csv" in kind else f"materialization_{kind}_default"]
        },
    }
    manifest["sources" if base == "source" else "nodes"][src] = {
        "resource_type": base,
        "name": "o",
        "source_name": "raw",
        "package_name": "shop",
        "original_file_path": "o.csv",
        "relation_name": source if base == "source" else "o",
        "columns": {"id": {"data_type": "bigint"}},
        "config": {"materialized": base} | (base_config or {}),
        "meta": meta or {},
    }
    if base == "seed":
        (root / "o.csv").write_text("id\n1\n", encoding="utf-8")
    (root / "target").mkdir()
    if catalog is not None:
        entry = {"columns": {"id": {"name": "id", "type": catalog, "index": 1}}}
        (root / "target" / "catalog.json").write_text(json.dumps({"nodes": {src: entry}}))
    (root / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = sverify_dbt.check(root, counterexamples=0)
    # A Python model `w` is never read.
    assert all(m.refused is None for m in result.models if m.name != "w"), str(result)
    return result


def _skippable(result: CheckResult) -> list[str | None]:
    return [t.name for t in result.skippable]


def _marked(result: CheckResult, name: str, note: str = NOTE) -> bool:
    return any(note in n for n in result[name].notes)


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


ANEW = {"full_refresh": True, "column_types": {"id": "bigint"}}
READERS = [("up", {"materialized": "table"}), LAST]


@pytest.mark.parametrize("catalog", [None, "BIGINT"])
@pytest.mark.parametrize(
    ("config", "overrides"),
    [
        ({}, ()),
        ({"column_types": {"id": "bigint"}}, ()),
        (ANEW | {"full_refresh": False}, ()),
        ({"full_refresh": True}, ()),
        # dbt matches the key by its exact name, so it infers the column's type.
        (ANEW | {"column_types": {"ID": "bigint"}}, ()),
        (ANEW, ("seed",)),
        (ANEW, ("default__reset_csv_table",)),
        (ANEW, ("duckdb__create_csv_table",)),
        (ANEW, ("reset_csv_table",)),
    ],
    ids=[
        *("yaml", "column-types", "false", "untyped", "another-name", "overridden"),
        *("reset-macro", "create-macro", "undispatched-macro"),
    ],
)
def test_the_readers_of_a_seed_keep_their_tests(
    tmp_path: Path, config: dict[str, Any], overrides: tuple[str, ...], catalog: str | None
) -> None:
    """With or without a catalog, which describes the table of an earlier build."""
    result = _check(
        tmp_path, READERS, base="seed", base_config=config, catalog=catalog, overrides=overrides
    )
    for name in ("up", "down"):
        assert [t.status for t in result[name].tests] == ["proved"], str(result)
        [note] = [n for n in result[name].notes if NOTE in n]
        assert "it reads ref('o'), " in note
        assert "`full_refresh: true` in the config of ref('o')" in note
    assert _skippable(result) == []


def test_a_seed_made_anew_in_each_build_keeps_the_skips(tmp_path: Path) -> None:
    result = _check(tmp_path, READERS, base="seed", base_config=ANEW)
    assert _skippable(result) == ["up_id", "down_id"]
    assert not _marked(result, "up")


@pytest.mark.parametrize(("config", "type_"), [(ANEW, "BIGINT"), ({}, "VARCHAR")])
def test_a_seed_made_anew_has_its_column_types(
    tmp_path: Path, config: dict[str, Any], type_: str
) -> None:
    """The catalog describes the table before this build."""
    result = _check(tmp_path, READERS, base="seed", base_config=config, catalog="VARCHAR")
    assert str(result["up"].types["id"]) == type_


def test_a_seed_on_spark_is_not_known_to_be_made_anew(tmp_path: Path) -> None:
    pytest.importorskip("sverify_spark")
    result = _check(tmp_path, READERS, base="seed", base_config=ANEW, adapter="spark")
    assert [t.status for t in result["down"].tests] == ["proved"]
    assert _marked(result, "up") and "full_refresh" not in str(result)
    assert _skippable(result) == []


def test_the_readers_of_a_snapshot_keep_their_tests(tmp_path: Path) -> None:
    """dbt never makes its table anew, whatever `full_refresh` says."""
    config = {"full_refresh": True}
    result = _check(tmp_path, READERS, base="snapshot", base_config=config, catalog="BIGINT")
    assert [t.status for t in result["down"].tests] == ["proved"]
    assert _marked(result, "up") and _marked(result, "down")
    assert "in the config of" not in str(result)
    assert _skippable(result) == []


def test_a_contract_on_a_table_ends_the_mark_of_a_seed(tmp_path: Path) -> None:
    result = _check(tmp_path, [("up", CONTRACT | {"columns": BIGINT}), LAST], base="seed")
    assert _skippable(result) == ["down_id"]


def test_a_source_typed_by_its_yaml_alone_keeps_the_skips(tmp_path: Path) -> None:
    """The project doesn't build its table, so its stated types are the assumption."""
    assert _skippable(_check(tmp_path, READERS)) == ["up_id", "down_id"]


@pytest.mark.parametrize("catalog", [False, True], ids=["no-catalog", "catalog"])
@pytest.mark.parametrize("anew", [False, True], ids=["plain", "full-refresh"])
def test_a_seed_whose_type_changed(make_project, anew: bool, catalog: bool) -> None:
    """dbt keeps the seed's `DECIMAL(10,2)` column, whose 1.20 and 1.40 are both 1 in `down`,
    unless the seed's config makes the table anew: then its new `VARCHAR` column has 1.20 and
    1.40, which `other` keeps apart."""
    from conftest import dbt

    def seed(type_: str) -> str:
        return json.dumps(
            {
                "version": 2,
                "seeds": [
                    {
                        "name": "s",
                        "config": {"column_types": {"id": "bigint", "amount": type_}}
                        | ({"full_refresh": True} if anew else {}),
                        "columns": [
                            {"name": "id", "data_tests": ["unique", "not_null"]},
                            {"name": "amount", "data_tests": ["unique", "not_null"]},
                        ],
                    }
                ],
            }
        )

    old, new = ("varchar", "integer") if anew else ("decimal(10,2)", "integer")
    values = "1,1\n2,2\n" if anew else "1,1.20\n2,1.40\n"
    root = make_project(
        {
            "seeds/s.csv": f"id,amount\n{values}",
            "seeds/_s.yml": seed(old),
            "models/down.sql": "select cast(amount as integer) as a, amount from {{ ref('s') }}\n",
            "models/last.sql": "select cast(amount as integer) as b from {{ ref('down') }}\n",
            "models/_m.yml": """\
            version: 2
            models:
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
    if catalog:
        dbt(root, "docs", "generate")
    (root / "seeds" / "_s.yml").write_text(seed(new))
    dbt(root, "compile")
    result = sverify_dbt.check(root, counterexamples=0)

    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.name: str(r.status) for r in run.result.results}
    failed = {n for n, s in status.items() if s in ("fail", "warn")}
    readers = {"unique_down_a", "unique_last_b"}
    assert failed == (set() if anew else readers), status
    assert not failed & set(_skippable(result)), str(result)
    if anew:
        assert readers <= set(_skippable(result)), str(result)
    elif not catalog:
        assert readers <= {t.name for t in result.proved_tests}, str(result)


def _writer(kind: str, name: str | None, **config: Any) -> dict[str, Any]:
    return {"resource_type": kind, "relation_name": name, "config": config}


@pytest.mark.parametrize(
    ("source", "writer"),
    [
        ("o", _writer("model", "o", materialized="table")),
        ("o", _writer("model", "o", materialized="view")),
        ("o", _writer("model", "o", materialized="incremental")),
        ("o", _writer("seed", "o", materialized="seed", **ANEW)),
        ("o", _writer("snapshot", "o", materialized="snapshot")),
        ("db.main.o", _writer("model", '"DB"."Main"."O"', materialized="table")),
        # The source states no database, or no schema either.
        ("main.o", _writer("model", "db.main.o", materialized="table")),
        ("o", _writer("model", "db.main.o", materialized="table")),
    ],
    ids=[
        *("table", "view", "incremental", "seed", "snapshot"),
        *("another-case", "no-database", "no-schema"),
    ],
)
def test_the_readers_of_a_source_the_project_builds_keep_their_tests(
    tmp_path: Path, source: str, writer: dict[str, Any]
) -> None:
    """dbt may run the source's tests before it builds the table (#6511)."""
    result = _check(tmp_path, READERS, source=source, writer=writer)
    for name in ("up", "down"):
        assert [t.status for t in result[name].tests] == ["proved"], str(result)
        [note] = [n for n in result[name].notes if OWN in n]
        assert "it reads source('raw', 'o') (written by ref('w')), " in note
        assert "Read the table with ref('w') instead of source()" in note
        assert not _marked(result, name)
    assert _skippable(result) == []


@pytest.mark.parametrize(
    ("source", "writer"),
    [
        ("o", _writer("model", "p", materialized="table")),
        ("main.o", _writer("model", "other.o", materialized="table")),
        ("one.main.o", _writer("seed", "two.main.o", materialized="seed")),
        ("o", _writer("model", None, materialized="ephemeral")),
    ],
    ids=["another-name", "another-schema", "another-database", "ephemeral"],
)
def test_the_readers_of_a_source_no_relation_writes_keep_the_skips(
    tmp_path: Path, source: str, writer: dict[str, Any]
) -> None:
    result = _check(tmp_path, READERS, source=source, writer=writer)
    assert _skippable(result) == ["up_id", "down_id"]
    assert not _marked(result, "up", OWN)


def test_a_contract_on_a_table_ends_the_mark_of_a_source(tmp_path: Path) -> None:
    writer = _writer("model", "o", materialized="table")
    models = [("up", CONTRACT | {"columns": BIGINT}), LAST]
    result = _check(tmp_path, models, writer=writer)
    assert _marked(result, "up", OWN) and not _marked(result, "down", OWN)
    assert _skippable(result) == ["down_id"]


@pytest.mark.parametrize("change", ["rows", "type"])
@pytest.mark.parametrize("over", ["model", "seed"])
def test_a_source_over_a_table_the_project_builds(make_project, over: str, change: str) -> None:
    """The issue's steps with dbt on one thread: after the change, `a` is 1 twice."""
    from conftest import dbt

    def seed(type_: str) -> str:
        config = {"column_types": {"id": "bigint", "amount": type_}}
        return json.dumps({"version": 2, "seeds": [{"name": "s", "config": config}]})

    first, then = ("1,1\n2,2\n", "1,1\n2,1\n") if change == "rows" else ("1,1.2\n2,2.4\n",) * 2
    old = new = "integer"
    built = "select id, cast(amount as integer) as amount from {{ ref('s') }}\n"
    rebuilt = built
    if change == "type":
        # The table has decimals after the change, where the source states integers.
        then = "1,1.2\n2,1.4\n"
        if over == "model":
            old = new = "decimal(10,2)"
            rebuilt = "select id, amount from {{ ref('s') }}\n"
        else:
            old = "decimal(10,2)"  # the seed's table keeps it
    root = make_project(
        {
            "seeds/s.csv": f"id,amount\n{first}",
            "seeds/_s.yml": seed(old),
            "models/built.sql": built,
            "models/m.sql": (
                "select cast(amount as integer) as a, amount from {{ source('app', 'o') }}\n"
            ),
            "models/last.sql": "select cast(amount as integer) as b from {{ ref('m') }}\n",
            "models/_m.yml": f"""\
            version: 2
            sources:
              - name: app
                schema: main
                tables:
                  - name: o
                    identifier: {"built" if over == "model" else "s"}
                    columns:
                      - {{name: amount, data_type: integer, data_tests: [unique, not_null]}}
            models:
              - name: built
                config: {{materialized: table}}
              - name: m
                columns:
                  - {{name: a, data_tests: [{{unique: {{config: {{severity: warn}}}}}}]}}
                  - {{name: amount, data_tests: [unique, not_null]}}
              - name: last
                columns: [{{name: b, data_tests: [unique]}}]
            """,
        }
    )
    dbt(root, "build", "--select", "s", "built")
    dbt(root, "build", "--exclude", "test_type:data")
    (root / "seeds" / "s.csv").write_text(f"id,amount\n{then}")
    (root / "seeds" / "_s.yml").write_text(seed(new))
    (root / "models" / "built.sql").write_text(rebuilt)
    dbt(root, "compile")
    result = sverify_dbt.check(root, counterexamples=0)
    readers = {"unique_m_a", "unique_last_b"}
    assert readers <= {t.name for t in result.proved_tests}, str(result)
    assert _skippable(result) == [], str(result)

    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.name: str(r.status) for r in run.result.results}
    if (over, change) != ("seed", "rows"):  # there dbt's order decides
        assert status["unique_m_a"] == "warn", status


FILE = {"external_location": "o.parquet"}


@pytest.mark.parametrize(
    ("kind", "meta", "overrides"),
    [
        ("external", FILE, ()),
        ("external", {"plugin": "excel"}, ()),
        ("a_packages_own", FILE, ()),
        ("table", FILE, ("table",)),
    ],
    ids=["external", "plugin-source", "unknown", "overridden"],
)
def test_the_readers_of_a_file_keep_their_tests_where_the_project_writes_files(
    tmp_path: Path, kind: str, meta: dict[str, Any], overrides: tuple[str, ...]
) -> None:
    """dbt may run the source's tests before it writes the file (#6525)."""
    writer = _writer("model", "w", materialized=kind)
    models = [("up", {"materialized": "view"}), ("down", {"materialized": "view"})]
    result = _check(tmp_path, models, writer=writer, meta=meta, overrides=overrides)
    for name in ("up", "down"):
        assert [t.status for t in result[name].tests] == ["proved"], str(result)
        [note] = [n for n in result[name].notes if FILES in n]
        assert "it reads source('raw', 'o'), " in note and "(ref('w'))" in note
        assert not _marked(result, name) and not _marked(result, name, OWN)
    assert _skippable(result) == []


@pytest.mark.parametrize(
    ("writer", "meta"),
    [
        (None, FILE),
        (_writer("model", "w", materialized="table"), FILE),
        (_writer("model", "w", materialized="incremental"), {"plugin": "excel"}),
        (_writer("seed", "w", materialized="seed"), FILE),
        # The source is a table of the database.
        (_writer("model", "w", materialized="external"), None),
    ],
    ids=["no-writer", "table", "incremental", "seed", "no-file"],
)
def test_the_readers_of_a_file_keep_the_skips_where_the_project_writes_none(
    tmp_path: Path, writer: dict[str, Any] | None, meta: dict[str, Any] | None
) -> None:
    result = _check(tmp_path, READERS, writer=writer, meta=meta)
    assert _skippable(result) == ["up_id", "down_id"]
    assert not _marked(result, "up", FILES)


def test_a_contract_on_a_table_ends_the_mark_of_a_file(tmp_path: Path) -> None:
    writer = _writer("model", "w", materialized="external")
    models = [("up", CONTRACT | {"columns": BIGINT}), LAST]
    result = _check(tmp_path, models, writer=writer, meta=FILE)
    assert _marked(result, "up", FILES) and not _marked(result, "down", FILES)
    assert _skippable(result) == ["down_id"]


@pytest.mark.parametrize("change", ["rows", "type"])
@pytest.mark.parametrize("where", ["given", "default", "glob"])
def test_a_source_over_a_file_the_project_writes(make_project, where: str, change: str) -> None:
    """The issue's steps with dbt on one thread. After the change, `a` is 1 twice; a disabled
    `external` model writes nothing."""
    from conftest import dbt

    config = "materialized='external'" + ", location='out/b.parquet'" * (where != "default")
    built = f"{{{{ config({config}) }}}}\nselect id, %s as amount from {{{{ ref('s') }}}}\n"
    rows = change == "rows"
    kind = "integer" if rows else "decimal(10,2)"
    root = make_project(
        {
            "seeds/s.csv": "id,amount\n1,1\n2,2\n",
            "seeds/_s.yml": f"""\
            version: 2
            seeds:
              - name: s
                config: {{column_types: {{id: bigint, amount: "{kind}"}}}}
            """,
            "models/built.sql": built % "cast(amount as integer)",
            "models/m.sql": "select cast(amount as integer) as a from {{ source('app', 'o') }}\n",
            "models/_m.yml": """\
            version: 2
            sources:
              - name: app
                tables:
                  - name: o
                    meta: {external_location: "LOCATION"}
                    columns:
                      - {name: id, data_type: bigint}
                      - {name: amount, data_type: integer, data_tests: [unique, not_null]}
            models:
              - name: m
                columns: [{name: a, data_tests: [{unique: {config: {severity: warn}}}]}]
            """,
        }
    )
    (root / "out").mkdir()
    # dbt runs in another directory, so each path is absolute.
    folder = root / "out"
    files = {"given": "b.parquet", "default": "built.parquet", "glob": "*.parquet"}
    for path in (root / "models").iterdir():
        text = path.read_text().replace("LOCATION", str(folder / files[where]))
        path.write_text(text.replace("'out/", f"'{folder}/"))
    profile = (root / "profiles.yml").read_text()
    (root / "profiles.yml").write_text(
        profile.replace("type: duckdb", f"type: duckdb, external_root: '{folder}'")
    )
    dbt(root, "build", "--select", "s", "built")
    dbt(root, "build", "--exclude", "test_type:data")
    (root / "seeds" / "s.csv").write_text(f"id,amount\n1,1\n2,{'1' if rows else '1.4'}\n")
    sql = (root / "models" / "built.sql").read_text()
    (root / "models" / "built.sql").write_text(sql.replace("cast(amount as integer)", "amount"))
    dbt(root, "compile")
    result = sverify_dbt.check(root, counterexamples=0)
    assert "unique_m_a" in {t.name for t in result.proved_tests}, str(result)
    assert _marked(result, "m", FILES) and _skippable(result) == [], str(result)

    runner = pytest.importorskip("dbt.cli.main").dbtRunner()
    run = runner.invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root)])
    status = {r.node.name: str(r.status) for r in run.result.results}
    assert status["unique_m_a"] == "warn", status

    disabled = sql.replace("config(", "config(enabled=false, ")
    (root / "models" / "built.sql").write_text(disabled)
    dbt(root, "compile")
    result = sverify_dbt.check(root, counterexamples=0)
    assert _skippable(result) == ["unique_m_a"], str(result)
