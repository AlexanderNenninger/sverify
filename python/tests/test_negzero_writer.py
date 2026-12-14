"""The SQL writers print raw doubles (D31, #1461): `-0.0` reaches the results
as the reference has it, and `atan2` raises where its sign would decide
(D76), and a key is canonicalised
only where the engine's own boundary says so.

The model is the checker on the plan with the rows inlined; the written SQL
is `to_sql(written_plan(...), "duckdb")` run on a DuckDB table; both are read
by the sign of their zeros (`math.copysign`)."""

from __future__ import annotations

import json
import math
from typing import Any

import duckdb
import ibis
import pytest
from ibis import _

from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait
from sverify.sql.core._base import to_sql
from sverify.testing import LeanRaised

SCHEMA = ibis.schema({"k": "int64", "x": "float64"})
T = ibis.table(SCHEMA, name="t")
X = T.x
NEG_ZERO = -0.0


def signed(v: float | None) -> Any:
    """A double with the sign of a zero: `-0.0` and `+0.0` differ."""
    if v is None or isinstance(v, bool | int):
        return v
    if math.isnan(v):
        return "nan"
    # The model prints six digits.
    return (v, math.copysign(1.0, v)) if v == 0 else round(v, 6)


def on_duckdb(sql: str, rows: list[tuple[int, float]]) -> list[tuple[int, Any]]:
    db = duckdb.connect()
    db.execute("CREATE TABLE t(k BIGINT, x DOUBLE)")
    db.executemany("INSERT INTO t VALUES (?, ?)", rows)
    return sorted((k, signed(v)) for k, v in db.execute(sql).fetchall())


def written(expr, rows) -> list[tuple[int, Any]]:
    """The written plan's result on DuckDB."""
    return on_duckdb(to_sql(written_plan(json.dumps(to_substrait(expr))), "duckdb"), rows)


def model(expr, rows) -> list[tuple[int, Any]]:
    plan = inline_tables(to_substrait(expr), {"t": rows})
    return sorted((k, signed(v)) for k, v in lean_values(json.dumps(plan)))


# A computed `-0.0`: `x * -1.0` of `0.0`, which IEEE gives and the model keeps.
COMPUTED = {
    "x * -1.0": T.select(T.k, v=X * -1.0),
    "-x": T.select(T.k, v=-X),
    "atan2(x * -1.0, 1.0)": T.select(T.k, v=(X * -1.0).atan2(1.0)),
    "atan2(-x, 1.0)": T.select(T.k, v=(-X).atan2(1.0)),
    "abs(x * -1.0)": T.select(T.k, v=(X * -1.0).abs()),
    "floor(x * -1.0)": T.select(T.k, v=(X * -1.0).floor().cast("float64")),
    "x * -1.0 + 0.0": T.select(T.k, v=X * -1.0 + 0.0),
}


@pytest.mark.parametrize("label", COMPUTED)
def test_a_computed_zero_is_the_models_on_the_written_plan(label: str) -> None:
    rows = [(0, 0.0), (1, 2.0), (2, -3.0)]
    assert written(COMPUTED[label], rows) == model(COMPUTED[label], rows), label


@pytest.mark.parametrize("y", ["x * -1.0", "x"])
def test_atan2_of_a_zero_and_a_negative_raises_in_the_model_and_on_duckdb(y: str) -> None:
    """`atan2(±0.0, -1.0)` is `±π`, which would tell the two zeros apart: the
    reference raises there, of either zero (D76), and so does the written plan
    (#1461's witness was `atan2(x * -1.0, -1.0) < 0` at `x = 0`)."""
    expr = T.select(T.k, v=(X * -1.0 if y == "x * -1.0" else X).atan2(-1.0))
    rows = [(0, 0.0)]
    with pytest.raises(LeanRaised):
        model(expr, rows)
    with pytest.raises(duckdb.Error):
        written(expr, rows)


@pytest.mark.parametrize("y", [0.0, NEG_ZERO])
def test_atan2_of_a_zero_and_nan_is_nan_in_the_model_and_on_duckdb(y: float) -> None:
    """A NaN `x` is not at most 0 (D36: NaN is above every number), so
    `atan2(±0.0, NaN)` does not raise: its NaN passes, in the model and in
    the written plan."""
    expr = T.select(T.k, v=X.atan2(ibis.literal(math.nan)))
    rows = [(0, y)]
    assert model(expr, rows) == written(expr, rows) == [(0, "nan")]


@pytest.mark.parametrize(
    ("label", "expr", "want"),
    [
        ("ln(-0.0)", lambda x: x.ln(), "domain"),
        ("log10(-0.0)", lambda x: x.log10(), "domain"),
        ("atan2(-0.0, 0.0)", lambda x: x.atan2(0.0), "domain"),
        ("atan2(-0.0, -2.0)", lambda x: x.atan2(-2.0), "domain"),
        ("1.0 / -0.0", lambda x: 1.0 / x, "division"),
        ("1.0 % -0.0", lambda x: 1.0 % x, "division"),
    ],
)
def test_the_guards_still_raise_on_a_negative_zero(label: str, expr, want: str) -> None:
    """The guards compare with `= 0`, which holds for `-0.0` too."""
    t = T.select(T.k, v=expr(X * -1.0))
    sql = to_sql(written_plan(json.dumps(to_substrait(t))), "duckdb")
    with pytest.raises(duckdb.Error):
        on_duckdb(sql, [(0, 0.0)])


def test_round_and_ceil_print_duckdbs_own() -> None:
    """`round(x)` of a negative value that rounds to zero is IEEE's `-0.0`, the
    reference's (D75), and of `-0.0` itself `-0.0` (`FloatCode.round_negZero`):
    the writer prints DuckDB's own `ROUND`, with no template."""
    rows = [(0, -0.4), (1, NEG_ZERO), (2, 0.0), (3, 2.5), (4, -2.5)]
    for expr in (
        T.select(T.k, v=X.round()),
        T.select(T.k, v=X.ceil().cast("float64")),
        T.select(T.k, v=X.round(2)),
    ):
        assert written(expr, rows) == model(expr, rows)
    # No zero-sign template (`CASE WHEN x < 0 AND ROUND(x) = 0 THEN 0.0 …`): Ibis's
    # `round()` is a BIGINT, whose cast keeps its own truncation `CASE` (duckdb-R9).
    sql = to_sql(written_plan(json.dumps(to_substrait(T.select(T.k, v=X.round())))), "duckdb")
    assert "ROUND(" in sql and "THEN CAST('0' AS DOUBLE)" not in sql


# A stored `-0.0` reaches the model: the plan's literal keeps the sign.
STORED = {
    "x": T.select(T.k, v=X),
    "-x": T.select(T.k, v=-X),
    "atan2(x, 1.0)": T.select(T.k, v=X.atan2(1.0)),
    "sqrt(x)": T.select(T.k, v=X.sqrt()),
    "x + 0.0": T.select(T.k, v=X + 0.0),
    "x = 0.0": T.select(T.k, v=(X == 0.0)),
    "x < 0.0": T.select(T.k, v=(X < 0.0)),
    "round(x)": T.select(T.k, v=X.round()),
}


@pytest.mark.parametrize("label", STORED)
def test_a_stored_zero_is_the_models_on_the_written_plan(label: str) -> None:
    rows = [(0, NEG_ZERO), (1, 0.0), (2, 1.5)]
    expr = STORED[label]
    assert written(expr, rows) == model(expr, rows), label
    # and the model keeps the stored sign: `atan2(-0.0, 1.0)` is `-0.0`.
    if label == "atan2(x, 1.0)":
        assert model(expr, rows)[0] == (0, (0.0, -1.0))


def test_abs_of_a_negative_zero_is_a_positive_zero() -> None:
    """D57 (#3774): `abs` clears the sign, in the model and in the written SQL."""
    rows = [(0, NEG_ZERO), (1, 0.0), (2, -1.5)]
    expr = T.select(T.k, v=X.abs())
    want = [(0, (0.0, 1.0)), (1, (0.0, 1.0)), (2, 1.5)]
    assert model(expr, rows) == want
    assert written(expr, rows) == want


def test_the_zeros_are_one_key_at_the_identity_boundaries() -> None:
    """Grouping, `IN` and a comparison read `-0.0` as `0.0` on DuckDB
    (duckdb-float-signs); the written plan adds no canon."""
    rows = [(0, NEG_ZERO), (1, 0.0), (2, NEG_ZERO)]
    groups = T.group_by("x").aggregate(n=T.k.count()).select(k=_.n, v=_.n)
    assert written(groups, rows) == model(groups, rows) == [(3, 3)]
    member = T.select(T.k, v=X.isin([0.0]))
    assert written(member, rows) == model(member, rows) == [(0, True), (1, True), (2, True)]


@pytest.mark.parametrize("order", [[0, 1, 2], [2, 1, 0], [1, 2, 0]])
def test_the_representative_of_a_zero_class_is_a_member_whatever_the_row_order(order) -> None:
    """D31 leaves the zero of a `MIN`, `MAX`, group key or `DISTINCT` row open:
    DuckDB's pick depends on row order, and the written plan gives it, a member of
    the class (D47 rule 1, as amended; ruling 301)."""
    base = [(0, NEG_ZERO), (1, 0.0), (2, NEG_ZERO)]
    rows = [base[i] for i in order]
    for agg in (X.min(), X.max()):
        expr = T.aggregate(v=agg).mutate(k=ibis.literal(0)).select("k", "v")
        assert [(k, v[0]) for k, v in written(expr, rows)] == [(0, 0.0)]
        assert model(expr, rows)[0][1][0] == 0.0
    keys = T.group_by("x").aggregate(n=T.k.count()).select(k=_.n, v=_.x)
    assert [(k, v[0]) for k, v in written(keys, rows)] == [(3, 0.0)]
    distinct = T.select(T.k * 0, v=X).distinct()
    assert [(k, v[0]) for k, v in written(distinct, rows)] == [(0, 0.0)]


@pytest.mark.parametrize("pair", [(NEG_ZERO, 0.0), (0.0, NEG_ZERO)])
def test_least_and_greatest_of_both_zeros_keep_the_first_argument(pair) -> None:
    """The reference keeps the first argument unless the second is strictly
    better (`Value.pick`), so `greatest(-0.0, 0.0)` is `-0.0` and
    `greatest(0.0, -0.0)` is `0.0`; DuckDB's written plan does the same."""
    rows = [(0, pair[0])]
    other = ibis.literal(pair[1])
    for expr in (
        T.select(T.k, v=ibis.least(X, other)),
        T.select(T.k, v=ibis.greatest(X, other)),
    ):
        assert written(expr, rows) == model(expr, rows)
        assert written(expr, rows)[0][1][1] == math.copysign(1.0, pair[0])


def test_sum_and_average_of_negative_zeros_are_positive_in_the_model_and_on_duckdb() -> None:
    rows = [(0, NEG_ZERO), (1, NEG_ZERO)]
    for fn in ("sum", "mean"):
        expr = T.aggregate(v=getattr(X, fn)()).mutate(k=ibis.literal(0)).select("k", "v")
        assert written(expr, rows) == model(expr, rows) == [(0, (0.0, 1.0))]


@pytest.mark.parametrize("threads", [1, 4])
@pytest.mark.parametrize("order", [[0, 1, 2, 3], [1, 0, 3, 2], [3, 2, 1, 0], [2, 0, 3, 1]])
def test_quantiles_and_median_of_mixed_zeros_are_a_zero(order, threads) -> None:
    """DuckDB's quantiles and `median` of equal zeros pick one by row order and
    threads; the reference allows both (`contAllowed`, D45), and the writer leaves
    DuckDB's pick, which the exact level names open (ruling 411)."""
    base = [(0, NEG_ZERO), (1, 0.0), (2, NEG_ZERO), (3, 0.0)]
    rows = [base[i] for i in order]
    for agg in (X.quantile(0.5), X.median(), X.quantile(0.0), X.quantile(1.0)):
        expr = T.aggregate(v=agg).mutate(k=ibis.literal(0)).select("k", "v")
        sql = to_sql(written_plan(json.dumps(to_substrait(expr))), "duckdb")
        db = duckdb.connect()
        db.execute(f"SET threads = {threads}")
        db.execute("CREATE TABLE t(k BIGINT, x DOUBLE)")
        db.executemany("INSERT INTO t VALUES (?, ?)", rows)
        [(k, v)] = db.execute(sql).fetchall()
        assert (k, v) == (0, 0.0), agg


@pytest.mark.parametrize("threads", [1, 4])
@pytest.mark.parametrize("order", [[0, 1, 2, 3], [1, 0, 3, 2], [3, 2, 1, 0], [2, 0, 3, 1]])
def test_a_grouped_quantile_disc_of_mixed_zeros_is_a_zero(order, threads) -> None:
    """`quantile_disc` of equal zeros picks one by row order and threads (D45), a
    member of the class."""
    from sverify.engine import connect, plan_json

    base = [(0, NEG_ZERO), (0, 0.0), (1, NEG_ZERO), (1, 0.0)]
    rows = [base[i] for i in order]
    con = connect()
    con.create("t", SCHEMA, rows)
    for q in ("0.0", "0.5", "1.0"):
        plan = plan_json(con, f"SELECT k, quantile_disc(x, {q}) AS v FROM t GROUP BY k", "duckdb")
        sql = to_sql(written_plan(plan), "duckdb")
        db = duckdb.connect()
        db.execute(f"SET threads = {threads}")
        db.execute("CREATE TABLE t(k BIGINT, x DOUBLE)")
        db.executemany("INSERT INTO t VALUES (?, ?)", rows)
        got = sorted((k, v) for k, v in db.execute(sql).fetchall())
        assert got == [(0, 0.0), (1, 0.0)], q
        # The model returns one member of the class (D45); the zeros are equal.
        model_rows = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
        assert sorted((k, v) for k, v in model_rows) == [(0, 0.0), (1, 0.0)], q


@pytest.mark.parametrize("threads", [1, 4])
@pytest.mark.parametrize("order", [[0, 1, 2, 3], [1, 0, 3, 2], [3, 2, 1, 0], [2, 0, 3, 1]])
def test_a_framed_min_and_max_of_mixed_zeros_are_a_zero(order, threads) -> None:
    """DuckDB keeps the zero it read last in a frame, a member of the class."""
    base = [(0, NEG_ZERO), (1, 0.0), (2, NEG_ZERO), (3, 0.0)]
    rows = [base[i] for i in order]
    w = ibis.window(order_by=T.k, preceding=1, following=0)
    for agg in (X.min(), X.max()):
        expr = T.select(T.k, v=agg.over(w))
        sql = to_sql(written_plan(json.dumps(to_substrait(expr))), "duckdb")
        db = duckdb.connect()
        db.execute(f"SET threads = {threads}")
        db.execute("CREATE TABLE t(k BIGINT, x DOUBLE)")
        db.executemany("INSERT INTO t VALUES (?, ?)", rows)
        got = sorted(db.execute(sql).fetchall())
        assert got == [(k, 0.0) for k in range(4)], agg
