"""A proved test whose proof assumes something that dbt doesn't check runs (#6342,
ruling 631), and one beside such an assumption is skipped where it holds without it (#6353)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

import sverify_dbt
from sverify_dbt.adapters import DuckDBEngine

if TYPE_CHECKING:
    from pathlib import Path

    from sverify_dbt.result import CheckResult

V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
SRC, MODEL, READER = "source.shop.raw.o", "model.shop.m", "model.shop.reader"
RANGE = "dbt_utils.accepted_range"
Tests = list[tuple[str, str | None, dict[str, Any]]]
CAP = "dbt_expectations.expect_table_row_count_to_be_between"


def _check(
    root: Path,
    adapter: str,
    columns: dict[str, str],
    sql: str,
    on_source: Tests,
    on_model: Tests,
    contract: bool = False,
    **config: Any,
) -> CheckResult:
    """The check of one model over one source, and of a model that reads it."""

    def test(on: str, kind: str, column: str | None, kwargs: dict[str, Any]) -> dict[str, Any]:
        ns, _, base = kind.rpartition(".")
        return {
            "resource_type": "test",
            "name": f"{base}_{column}",
            "original_file_path": "m.yml",
            "attached_node": on,
            "column_name": column,
            "depends_on": {"nodes": [on], "macros": [f"macro.{ns or 'dbt'}.test_{base}"]},
            "test_metadata": {"name": base, "namespace": ns or None, "kwargs": kwargs},
            "config": config if on == MODEL else {},
        }

    def model(name: str, sql: str, reads: str) -> dict[str, Any]:
        return {
            "resource_type": "model",
            "name": name,
            "original_file_path": f"{name}.sql",
            "relation_name": name,
            "compiled_code": sql,
            "depends_on": {"nodes": [reads]},
            "config": {"materialized": "table"},
            "columns": {},
        }

    out = on_model[0][1]
    m = model("m", sql, SRC)
    if contract:  # A view's DDL enforces no constraint.
        m["config"] = {"materialized": "view", "contract": {"enforced": True}}
        m["contract"] = {"enforced": True}
        m["columns"] = {
            out: {"name": out, "data_type": "bigint", "constraints": [{"type": "not_null"}]}
        }
    tests = [test(SRC, *t) for t in on_source] + [test(MODEL, *t) for t in on_model]
    tests.append(test(READER, "not_null", out, {}))
    manifest = {
        "metadata": {"dbt_schema_version": V12, "adapter_type": adapter, "project_name": "shop"},
        "nodes": {
            MODEL: m,
            READER: model("reader", f"select {out} from m", MODEL),
            **{f"test.shop.t{i}": t for i, t in enumerate(tests)},
        },
        "sources": {
            SRC: {
                "resource_type": "source",
                "name": "o",
                "source_name": "raw",
                "relation_name": "o",
                "columns": {c: {"data_type": t} for c, t in columns.items()},
            }
        },
    }
    (root / "target").mkdir()
    (root / "target" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return sverify_dbt.check(root, counterexamples=0)


SUM: tuple[dict[str, str], str, Tests] = (
    {"g": "bigint", "x": "bigint"},
    "select g, sum(x) as s from o group by g",
    [("not_null", "g", {}), ("not_null", "x", {})],
)
PRODUCT: tuple[dict[str, str], str, Tests] = (
    {"a": "double", "b": "double"},
    "select a * b as s from o",
    [("not_null", "a", {}), ("not_null", "b", {})],
)
NOT_NULL: Tests = [("not_null", "s", {})]


def _bounds(*columns: str) -> Tests:
    return [(RANGE, c, {"min_value": 0, "max_value": 1000}) for c in columns] + [
        (CAP, None, {"min_value": 0, "max_value": 1_000_000})
    ]


@pytest.mark.parametrize(
    ("adapter", "case", "named"),
    [
        ("duckdb", SUM, "no SUM overflow at"),
        ("spark", SUM, "no SUM overflow at"),
        ("spark", PRODUCT, "no overflow to infinity at"),
    ],
    ids=["duckdb-sum", "spark-sum", "spark-product"],
)
def test_a_proof_with_an_unchecked_assumption_keeps_its_test_in_the_build(
    tmp_path: Path, adapter: str, case: Any, named: str
) -> None:
    """DuckDB's integer `SUM` gives a wider integer past 64 bits, and Spark's double
    product an infinity. Spark raises at a partial sum in some orders of the rows only.
    Nothing would say that the proof doesn't cover the run."""
    columns, sql, source = case
    result = _check(tmp_path, adapter, columns, sql, source, NOT_NULL)
    m = result["m"]
    [t] = m.tests
    assert (t.status, t.must_run, t.skippable) == ("proved", True, False), t
    [note] = [n for n in m.notes if "dbt does not check" in n]
    assert named in note and m.assumed[0] in note and "accepted_range" in note
    assert "proved of its SELECT, and dbt build still runs them" in str(result)
    # The test runs, and stops the build where it fails: the reader assumes it.
    [r] = result["reader"].tests
    assert (r.status, r.skippable) == ("proved", True), r
    assert [t.name for t in result.skippable] == ["not_null_s"]


DOUBLES = {"g": "bigint", "x": "double"}
G: Tests = [("not_null", "g", {})]


@pytest.mark.parametrize(
    ("sql", "status"),
    [
        ("select g, sum(x) as s from o group by g", "proved"),
        ("select g, avg(x) as s from o group by g", "proved"),
        ("select g from (select g, sum(x) as s from o group by g) where s > 0", "not_proved"),
        ("select g from o group by g having sum(x) > 0", "not_proved"),
    ],
    ids=["sum", "avg", "filter", "having"],
)
def test_a_key_beside_a_sum_of_doubles_is_skipped_unless_the_sum_picks_the_rows(
    tmp_path: Path, sql: str, status: str
) -> None:
    """A double past its range is an infinity on DuckDB, as its table says, so what
    reads neither it nor the rows it picks holds all the same."""
    tests: Tests = [*G, ("unique", "g", {})]
    result = _check(tmp_path, "duckdb", DOUBLES, sql, [*G, ("not_null", "x", {})], tests)
    m = result["m"]
    assert m.assumed, str(result)
    assert [(t.status, t.skippable) for t in m.tests] == [(status, status == "proved")] * 2, m
    assert not any("dbt does not check" in n for n in m.notes), m.notes


def test_a_test_that_reads_the_double_runs_and_its_neighbour_does_not(tmp_path: Path) -> None:
    sql = "select a, a * b as s from o"
    result = _check(
        tmp_path, "spark", PRODUCT[0], sql, PRODUCT[2], [*NOT_NULL, ("not_null", "a", {})]
    )
    assert [(t.status, t.skippable) for t in result["m"].tests] == [
        ("proved", False),
        ("proved", True),
    ], str(result)
    [note] = result["m"].notes
    assert note.startswith("not_null(s): proved under an assumption that dbt does not check")


@pytest.mark.parametrize(
    ("adapter", "case", "sql", "column"),
    [
        ("spark", PRODUCT, "select a from o where a * b > 0", "a"),
        ("duckdb", SUM, "select g from o group by g having sum(x) > 0", "g"),
    ],
    ids=["product", "having"],
)
def test_a_test_runs_where_an_assumed_value_picks_the_rows(
    tmp_path: Path, adapter: str, case: Any, sql: str, column: str
) -> None:
    result = _check(tmp_path, adapter, case[0], sql, case[2], [("not_null", column, {})])
    assert [(t.status, t.skippable) for t in result["m"].tests] == [("proved", False)], str(result)


@pytest.mark.parametrize("kind", ["bigint", "decimal(18, 2)"])
def test_a_key_beside_an_exact_sum_is_skipped_and_the_sums_own_test_runs(
    tmp_path: Path, kind: str
) -> None:
    """DuckDB's table says that the `SUM` raises, which is true of sverify's SQL and not of
    dbt's (ruling 631, amendment A). The proof of the key holds for any value there."""
    columns, sql, source = SUM
    tests: Tests = [*G, ("unique", "g", {}), *NOT_NULL]
    result = _check(tmp_path, "duckdb", {**columns, "x": kind}, sql, source, tests)
    assert [(t.status, t.skippable) for t in result["m"].tests] == [
        ("proved", True),
        ("proved", True),
        ("proved", False),
    ], str(result)
    [note] = result["m"].notes
    assert note.startswith("not_null(s): proved under an assumption that dbt does not check")


@pytest.mark.parametrize(
    ("adapter", "case", "bounded"),
    [("duckdb", SUM, "x"), ("spark", SUM, "x"), ("spark", PRODUCT, "ab")],
    ids=["duckdb-sum", "spark-sum", "spark-product"],
)
def test_bounds_on_the_inputs_bring_the_skip_back(
    tmp_path: Path, adapter: str, case: Any, bounded: str
) -> None:
    columns, sql, source = case
    result = _check(tmp_path, adapter, columns, sql, source + _bounds(*bounded), NOT_NULL)
    assert result["m"].assumed == [] and result["m"].notes == []
    assert [t.skippable for t in result["m"].tests] == [True]


def test_a_warn_test_beside_an_unchecked_assumption_is_not_assumed_downstream(
    tmp_path: Path,
) -> None:
    """`dbt build` goes on where it fails, so only its proof could justify assuming it."""
    result = _check(tmp_path, "duckdb", *SUM, NOT_NULL, severity="warn")
    assert [t.status for t in result["m"].tests] == ["proved"]
    assert [t.status for t in result["reader"].tests] == ["not_proved"]
    [left] = result["reader"].not_assumed
    assert "proved under an assumption that dbt does not check" in left


def test_a_test_of_the_columns_assumes_nothing(tmp_path: Path) -> None:
    """The number of columns holds whatever the sum gives."""
    count = ("dbt_expectations.expect_table_column_count_to_equal", None, {"value": 2})
    result = _check(tmp_path, "duckdb", *SUM, [*NOT_NULL, count])
    assert [(t.status, t.skippable) for t in result["m"].tests] == [
        ("proved", False),
        ("proved", True),
    ]


@pytest.mark.parametrize("bounded", [False, True])
def test_a_constraint_beside_an_unchecked_assumption_is_no_precondition(
    tmp_path: Path, bounded: bool
) -> None:
    """dbt runs no test for a constraint, and a view doesn't enforce it: only its proof
    could justify assuming it downstream."""
    columns, _, source = SUM
    sql = "select sum(x) as s from o group by g"
    count = ("dbt_expectations.expect_table_column_count_to_equal", "s", {"value": 1})
    on_source = source + (_bounds("x") if bounded else [])
    result = _check(tmp_path, "duckdb", columns, sql, on_source, [count], contract=True)
    assert [c.status for c in result["m"].constraints] == ["proved"], str(result)
    assert [t.status for t in result["reader"].tests] == ["proved" if bounded else "not_proved"]


TEXT = {"y": "varchar", "z": "varchar"}
ONE = "select z from o where z = 'a'"
ONLY_A: Tests = [("accepted_values", "z", {"values": ["a"]})]


def _text(root: Path, columns: dict[str, str] = TEXT, adapter: str = "duckdb") -> CheckResult:
    return _check(root, adapter, columns, ONE, [], ONLY_A)


@pytest.mark.parametrize(
    ("adapter", "declared"),
    [
        ("duckdb", "varchar collate nocase"),
        ("duckdb", "varchar collate 'nocase'"),
        ("duckdb", "VARCHAR COLLATE NOCASE.NOACCENT"),
        ("spark", "string collate UTF8_LCASE"),
    ],
)
def test_a_declared_collation_refuses_the_model(
    tmp_path: Path, adapter: str, declared: str
) -> None:
    """`z = 'a'` keeps `A` there. On DuckDB the test was proved, and dbt was told to skip it
    (#6984)."""
    got = _text(tmp_path, {**TEXT, "y": declared}, adapter)
    assert got["m"].refused
    if adapter == "duckdb":
        assert "the column y has the collation" in str(got)


def test_a_binary_collation_is_read(tmp_path: Path) -> None:
    [test] = _text(tmp_path, {**TEXT, "y": 'varchar collate "binary"'})["m"].tests
    assert test.status == "proved"


@pytest.mark.parametrize(
    ("hook", "refused"),
    [
        ("SET default_collation = 'nocase'", True),
        ("set global DEFAULT_COLLATION='NOCASE'", True),
        ("PRAGMA default_collation=NOACCENT", True),
        ("SET integer_division = true", True),
        ("SET default_null_order = 'nulls_first'", True),
        ("SET null_order = 'nulls_first'", True),
        ("SET default_order = 'DESC'", True),
        ("SET default_collation = 'binary'", False),
        ("SET threads = 2", False),
    ],
)
def test_a_hook_that_changes_duckdbs_reading_refuses_the_models(
    tmp_path: Path, hook: str, refused: bool
) -> None:
    _text(tmp_path)
    path = tmp_path / "target" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["nodes"][MODEL]["config"]["pre-hook"] = [{"sql": hook, "transaction": True}]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    got = sverify_dbt.check(tmp_path, counterexamples=0)
    assert bool(got["m"].refused) is refused
    if refused:
        assert "sverify reads the project's SQL as default_null_order=nulls_last" in str(got)


def test_no_setting_that_a_hook_may_not_change_has_another_name_unread() -> None:
    """DuckDB lists `null_order` beside `default_null_order`, with one description."""
    import duckdb

    rows = duckdb.connect().execute("SELECT name, description FROM duckdb_settings()").fetchall()
    about = dict(rows)
    read = {s.split("=")[0] for s in DuckDBEngine.ASSUMES.split(", ")}
    others = {n for n, d in rows if n not in read and d in {about.get(r) for r in read}}
    assert others == set(DuckDBEngine.OTHER_NAMES)


def test_the_settings_a_hook_may_not_change_are_the_profiles() -> None:
    """But for three that change no value a query gives: which rows raise, and row order."""
    from sverify._engine_settings import settings_of

    others = {"enable_optimizer", "disabled_optimizers", "preserve_insertion_order"}
    read = dict(s.split("=") for s in DuckDBEngine.ASSUMES.split(", "))
    want = {s.name: s.expected for s in settings_of("duckdb") if s.name not in others}
    assert read.pop("default_collation") == "binary"
    assert want.pop("default_collation") == ("",)
    assert read.keys() == want.keys()
    assert all(v in {str(x).lower() for x in want[k]} for k, v in read.items())
