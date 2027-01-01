"""Where the reference reads a DuckDB SQL text differently from DuckDB (#1484, D54).

`Report.dialect_differences` lists each construct the lift read with a value
the reference gives and DuckDB does not. The table is keyed by the `Profile`
fields in which the two profiles differ and the reference does not raise.
"""

import dataclasses
from pathlib import Path
from typing import Any, Literal

import ibis
import ibis.expr.operations as ops
import pyarrow as pa
import pytest

import sverify as sv
from _repo import needs_repo
from sverify import _dialect
from sverify._unsupported import UnsupportedError
from sverify.ibis_substrait import relations
from sverify.report import Report
from sverify.sql_lift.surface import DUCKDB, PORTABLE
from sverify_duckdb.sql import lift_duckdb as lift

SCHEMA = {"t": ibis.schema({"x": "float64", "d": "decimal(10,2)", "y": "float64"})}


def _found(sql: str, semantics: str = "portable") -> list[str]:
    return [d.key for d in lift(sql, SCHEMA, semantics).differences]


def test_each_silent_difference_is_refused_or_listed() -> None:
    """A `Profile` field in which the reference gives a value and DuckDB
    another value (neither a raise) is refused by the lift or has a row; a field that joins
    with neither fails."""
    keys = {
        f.name
        for f in dataclasses.fields(PORTABLE)
        if f.name != "name"
        and getattr(PORTABLE, f.name) != getattr(DUCKDB, f.name)
        and "ERROR" not in (getattr(PORTABLE, f.name), getattr(DUCKDB, f.name))
    }
    assert keys | _dialect.NATIVE == set(_dialect.TABLE)


@pytest.mark.parametrize(
    ("sql", "spelling"),
    [
        ("SELECT CAST(x AS INTEGER) AS a FROM t", "CAST(x AS BIGINT)"),
    ],
)
def test_a_narrower_rounding_cast_is_refused_with_its_spellings(sql: str, spelling: str) -> None:
    with pytest.raises(UnsupportedError) as e:
        lift(sql, SCHEMA, "portable")
    assert spelling in str(e.value)
    assert "round(CAST(d AS DOUBLE))" not in str(e.value)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(round(x, 2) AS BIGINT) AS a FROM t",
        "SELECT CAST((round(x, 2)) AS BIGINT) AS a FROM t",
    ],
)
def test_a_round_with_digits_casts_as_any_double(sql: str) -> None:
    """`round(2.567, 2)` is 2.57, which DuckDB's cast rounds to 3: the lift states that rounding."""
    assert _found(sql) == []


def test_a_parenthesised_round_lifts() -> None:
    assert _found("SELECT CAST((round(x)) AS BIGINT) AS a FROM t") == []


def test_the_where_of_each_plan_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """`where` is the query, or the requires or ensures condition the lift read."""
    from sverify import contracts
    from sverify._dialect import difference

    real = contracts.plan_and_differences

    def stub(schemas, query, semantics):
        text, _ = real(schemas, query, semantics)
        return text, (difference("corr_degenerate", "function corr", str(query)),)

    monkeypatch.setattr(contracts, "plan_and_differences", stub)
    r = sv.verify(
        "SELECT x FROM t WHERE x > 0",
        tables={"t": {"x": "DOUBLE"}},
        requires=["x < 10"],
        ensures=["x < 100"],
        counterexamples=0,
    )
    assert sorted(d.where for d in r.dialect_differences) == [
        "the ensures condition x < 100",
        "the query",
        "the requires condition x < 10",
    ]


def test_the_corr_construct_is_listed() -> None:
    assert _found("SELECT corr(x, y) AS c FROM t") == ["corr_degenerate"]


LISTS = {"t": ibis.schema({"l": "array<int64>", "x": "int64"})}


def _found_lists(sql: str, semantics: str = "portable") -> list[str]:
    return [d.key for d in lift(sql, LISTS, semantics).differences]


@pytest.mark.parametrize(
    "sql", ["SELECT list_contains(l, x) AS c FROM t", "SELECT list_has(l, NULL) AS c FROM t"]
)
def test_a_list_contains_with_a_needle_that_may_be_null_is_listed(sql: str) -> None:
    # DuckDB's own reading differs from the plan's under both semantics.
    assert _found_lists(sql) == ["list_contains_null_needle"]
    assert _found_lists(sql, "duckdb") == ["list_contains_null_needle"]


def test_a_literal_needle_is_not_listed() -> None:
    assert _found_lists("SELECT list_contains(l, 5) AS c FROM t") == []


def test_the_report_lists_a_list_contains() -> None:
    r = sv.verify(
        "SELECT list_contains(l, x) AS c FROM t",
        tables={"t": {"l": "BIGINT[]", "x": "BIGINT"}},
        counterexamples=0,
    )
    (d,) = r.dialect_differences
    assert (d.key, d.where) == ("list_contains_null_needle", "the query")
    assert "FALSE" in d.dialect and "NULL" in d.here
    assert Report.from_json(r.to_json()).dialect_differences == r.dialect_differences


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT l < CAST([1, NULL, 3] AS BIGINT[]) AS c FROM t",
        "SELECT l >= l AS c FROM t",
        "SELECT [1, 2] < [1, NULL, 3] AS c FROM t",
        "SELECT greatest(l, CAST([1] AS BIGINT[])) AS c FROM t",
        "SELECT l BETWEEN CAST([1] AS BIGINT[]) AND CAST([2, NULL] AS BIGINT[]) AS c FROM t",
    ],
)
def test_an_ordering_of_lists_that_may_hold_a_null_element_is_listed(sql: str) -> None:
    # D54, ruling 232 (#2163): the plan gives NULL where a NULL element decides the order.
    assert _found_lists(sql) == ["list_null_order"]
    assert _found_lists(sql, "duckdb") == ["list_null_order"]


@pytest.mark.parametrize(
    "sql",
    ["SELECT [1, 2] < [1, 3] AS c FROM t", "SELECT l = l AS c FROM t", "SELECT x < 1 AS c FROM t"],
)
def test_other_comparisons_are_not_listed_as_list_orders(sql: str) -> None:
    assert _found_lists(sql) == []


DECIMALS = {
    "t": ibis.schema(
        {
            "a": "int64",
            "i": "int32",
            "d": "decimal(38,30)",
            "e": "decimal(38,2)",
            "f": "decimal(20,2)",
        }
    )
}


@pytest.mark.parametrize(
    "test",
    [
        "a = d",
        "a = CAST(1 AS DECIMAL(38, 30))",
        "d < 1000000000",
        "d = e",
        "e >= 0.125",
        "a IS DISTINCT FROM d",
        "d BETWEEN 0 AND a",
        "CASE a WHEN d THEN TRUE END",
        "nullif(a, d) = 1",
    ],
)
def test_a_decimal_comparison_past_38_digits_is_listed(test: str) -> None:
    """Ruling 516, amendments A and B (#4351): DuckDB casts both sides to a
    `DECIMAL(38, s)` and raises on a value that does not fit; the plan
    compares the exact values, under both semantics."""
    for semantics in ("portable", "duckdb"):
        found = lift(f"SELECT {test} AS c FROM t", DECIMALS, semantics).differences
        assert [d.key for d in found] == ["decimal_compare_cast"]


@pytest.mark.parametrize(
    "test",
    ["d < 5", "d = 0", "a = f", "i = f", "e = f", "f > 0.125", "d = d", "e = 5", "d = NULL",
     "CAST(a AS DECIMAL(38, 30)) = d"],
)  # fmt: skip
def test_a_decimal_comparison_that_fits_lists_nothing(test: str) -> None:
    for semantics in ("portable", "duckdb"):
        assert lift(f"SELECT {test} AS c FROM t", DECIMALS, semantics).differences == ()


def test_the_example_of_the_decimal_comparison_raises_in_duckdb() -> None:
    import duckdb

    with pytest.raises(duckdb.ConversionException, match="Could not cast"):
        duckdb.connect().sql(
            "SELECT x = CAST(1 AS DECIMAL(38, 30)) FROM (SELECT 1000000000 x)"
        ).fetchall()


def test_a_construct_is_listed_once() -> None:
    assert _found("SELECT corr(x, y) AS a, corr(x, y) AS b FROM t") == ["corr_degenerate"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(round(x) AS BIGINT) AS a FROM t",
        "SELECT CAST(floor(x) AS BIGINT) AS a FROM t",
        "SELECT CAST(ceil(x) AS BIGINT) AS a FROM t",
        "SELECT CAST(round(CAST(d AS DOUBLE)) AS BIGINT) AS a FROM t",
        "SELECT CAST(x AS DOUBLE) AS a FROM t",
    ],
)
def test_the_spellings_lift_and_are_not_listed(sql: str) -> None:
    assert _found(sql) == []
    assert _found(sql, "duckdb") == []


def test_under_duckdb_semantics_nothing_is_listed() -> None:
    assert _found("SELECT corr(x, y) AS c FROM t", "duckdb") == []


def test_the_report_lists_the_difference_and_keeps_the_verdict() -> None:
    r = sv.verify(
        "SELECT corr(x, y) AS c FROM t",
        tables={"t": {"x": "DOUBLE", "y": "DOUBLE"}},
        requires=["x > 0 AND x < 100 AND y > 0 AND y < 100"],
        counterexamples=0,
    )
    (d,) = r.dialect_differences
    assert (d.key, d.where) == ("corr_degenerate", "the query")
    assert "NaN" in d.dialect
    assert any(n.startswith("dialect: ") for n in r.notes)
    assert Report.from_json(r.to_json()).dialect_differences == r.dialect_differences


def test_an_ibis_transformation_lists_nothing() -> None:
    t = ibis.table({"x": "float64"}, name="t")
    r = sv.verify(t.select(y=t.x.cast("int64")), counterexamples=0)
    assert r.dialect_differences == ()


TABLES = {
    "t": ibis.table(
        {"x": "float64", "y": "float64", "l": "array<int64>", "m": "array<int64>", "n": "int64",
         "d": "decimal(38,30)"},
        name="t",
    )
}  # fmt: skip


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize(
    ("sql", "key"),
    [
        ("SELECT corr(x, y) AS v FROM t", "corr_degenerate"),
        ("SELECT list_contains(m, n) AS v FROM t", "list_contains_null_needle"),
        ("SELECT l < m AS v FROM t", "list_null_order"),
        ("SELECT n = d AS v FROM t", "decimal_compare_cast"),
        ("SELECT x < y AS v FROM t", None),
    ],
)
def test_sql_inside_an_ibis_transformation_lists_what_the_text_does(
    sql: str, key: str | None, semantics: Literal["portable", "duckdb"]
) -> None:
    """Through `sv.sql` the report had no differences (#6033)."""
    schemas = {"t": TABLES["t"].schema()}
    ensures = ["v IS NULL OR v IS NOT NULL"]

    def report(query: str | ibis.Table, **kw: Any) -> Report:
        return sv.verify(query, ensures=ensures, semantics=semantics, counterexamples=0, **kw)

    text = report(sql, tables=schemas)
    step = report(sv.sql(sql, tables=TABLES, semantics=semantics))
    assert step.dialect_differences == text.dialect_differences
    found = {d.key for d in step.dialect_differences if d.where == "the query"}
    assert found == ({key} - {None} if (key, semantics) != ("corr_degenerate", "duckdb") else set())
    # Ibis operations above the step, and below it.
    above = report(sv.sql(sql, tables=TABLES, semantics=semantics).filter(ibis._.v.notnull()))
    below = report(sv.sql(sql, tables={"t": TABLES["t"].filter(ibis._.n > 0)}, semantics=semantics))
    for r in (above, below):
        assert {d.key for d in r.dialect_differences if d.where == "the query"} == found
        assert Report.from_json(r.to_json()).dialect_differences == r.dialect_differences


def test_every_sql_step_and_ibis_own_sql_is_listed() -> None:
    inner = sv.sql("SELECT l, m, l < m AS v FROM t", tables=TABLES)
    outer = sv.sql("SELECT l >= m AS w, v FROM u", tables={"u": inner})
    found = sv.verify(outer, counterexamples=0).dialect_differences
    assert sorted(d.sql for d in found) == ["t.l < t.m", "u.l >= u.m"]
    # `t.alias("a").sql(...)` as Ibis builds it: Ibis 12 asks DuckDB 2 for its schema, and fails.
    table: Any = TABLES["t"].op()
    parent = ops.AliasedRelation(parent=table, name="a")
    query = "SELECT l < m AS v FROM a"
    view = ops.SQLStringView(
        parent=parent, query=query, schema=relations.sql_view_schema(parent, query)
    )
    found = sv.verify(view.to_expr(), counterexamples=0).dialect_differences
    assert [d.sql for d in found] == ["a.l < a.m"]


def test_a_sql_condition_on_an_ibis_transformation_is_listed() -> None:
    t = TABLES["t"]
    r = sv.verify(t.select("l", "m"), ensures=["l < m"], counterexamples=0)
    assert [(d.key, d.where) for d in r.dialect_differences] == [
        ("list_null_order", "the ensures condition l < m")
    ]


@pytest.mark.parametrize("as_step", [False, True], ids=["text", "step"])
def test_a_querys_difference_is_listed_once_beside_its_conditions(as_step: bool) -> None:
    """The plan of an `ensures` condition holds the whole query."""
    sql = "SELECT l, m, l < m AS v FROM t"
    query = sv.sql(sql, tables=TABLES) if as_step else sql
    own = "l > m"
    report = sv.verify(
        query,
        tables=TABLES,
        requires={"t": ["l < m"]},
        ensures=["v IS NULL OR v", lambda t: t.v.notnull() | t.v.isnull(), own],
        counterexamples=0,
    )
    assert [(d.sql, d.where) for d in report.dialect_differences] == [
        ("t.l < t.m", "the requires condition l < m"),
        ("t.l > t.m", f"the ensures condition {own}"),
        ("t.l < t.m", "the query"),
    ]


def test_a_sql_step_of_a_pipeline_lists_its_differences() -> None:
    from sverify.io import StaticSource

    rows = pa.table({"l": pa.array([[1]], pa.list_(pa.int64()))})

    @sv.transform()
    def first(t: ibis.Table) -> ibis.Table:
        return t.select("l")

    node = first(StaticSource(rows, name="t")).pipe(sv.sql("SELECT l < l AS v FROM t"))
    assert [d.key for d in node.report.dialect_differences] == ["list_null_order"]


def test_sql_of_another_dialect_lists_no_difference_from_duckdb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spark's lift reads none of these constructs yet, so here it claims one."""
    pytest.importorskip("sverify_spark")
    from sverify.engine import plan_and_differences

    step = sv.sql("SELECT x < y AS v FROM t", tables=TABLES, dialect="spark")
    claim = (_dialect.difference("corr_degenerate", "function corr", "corr(x, y)"),)
    real = relations._lift
    monkeypatch.setattr(
        relations, "_lift", lambda *a: dataclasses.replace(real(*a), differences=claim)
    )
    assert plan_and_differences({}, step)[1] == ()


@needs_repo
def test_the_docs_name_each_key() -> None:
    text = (Path(__file__).parent.parent.parent / "docs" / "portable-semantics.md").read_text()
    section = text.split("## DuckDB SQL under the portable semantics", 1)[1].split("\n## ", 1)[0]
    for key in _dialect.TABLE:
        assert f"`{key}`" in section, key


def test_a_difference_has_the_refusal_category_and_the_sql_as_written() -> None:
    """#700, ruling 126: `construct` is the category `UnsupportedError.construct` uses;
    `sql` is the text, and what `str` prints."""
    r = sv.verify("SELECT corr(x, y) AS c FROM t", tables={"t": {"x": "DOUBLE", "y": "DOUBLE"}})
    (d,) = r.dialect_differences
    assert d.construct == "function corr"
    assert d.sql == "CORR(t.x, t.y)"
    assert str(d).startswith("CORR(t.x, t.y) in the query")


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(d AS BIGINT) AS a FROM t",
        "SELECT CAST(2.5 AS BIGINT) AS a FROM t",
        "SELECT CAST(d AS DECIMAL(10, 0)) AS a FROM t",
    ],
)
def test_a_cast_of_a_decimal_rounds_half_away_under_both_semantics(
    sql: str, semantics: str
) -> None:
    """#322: DuckDB's cast of a decimal rounds half away from zero, as the model's rescale
    does, so the lift reads it as that rescale and the exact cast, whichever the semantics."""
    assert _found(sql, semantics) == []
