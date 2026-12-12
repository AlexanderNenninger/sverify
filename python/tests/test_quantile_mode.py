"""`QUANTILE_DISC` and `MODE` on Polars and Spark (#2540): the value at `⌈n·q⌉`
of the sorted values, taken in integers (Polars's `quantile` and Spark's
`percentile_disc` read them as doubles: polars-quantile, spark-quantile), and of
the most frequent values the smallest (polars-mode; Spark's `mode(v, true)`,
spark-first-last), against DuckDB's."""

import datetime as dt
import json
import random

import ibis
import pyarrow as pa
import pytest

from _oracle import engine_rows
from sverify._lean_eval import inline_tables, lean_values
from sverify._unsupported import Unsupported
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan

SPECIAL = [float("nan"), 0.0, -0.0, float("inf"), -float("inf"), 1.0, -1.0, 2.5, 1e308, -1e308]


def _rows(seed: int = 2540) -> pa.Table:
    rng = random.Random(seed)
    k, i, x, s, d = [], [], [], [], []
    for g in range(60):
        for _ in range(rng.choice([0, 1, 2, 3, 5, 8, 13])):
            k.append(g)
            null = rng.random() < 0.1
            i.append(None if null else rng.choice([2**62 + 1, 2**62 + 3, -4, 0, 3, 3]))
            x.append(None if null else rng.choice(SPECIAL))
            s.append(None if null else rng.choice(["a", "b", "B", "", "é", "ab"]))
            d.append(None if null else dt.date(2020, 1, rng.randint(1, 4)))
    k += [60]  # a group without values
    i, x, s, d = i + [None], x + [None], s + [None], d + [None]
    return pa.table({"k": pa.array(k, pa.int64()), "i": pa.array(i, pa.int64()),
                     "x": pa.array(x, pa.float64()), "s": pa.array(s, pa.string()),
                     "d": pa.array(d, pa.date32())})  # fmt: skip


ROWS = _rows()
T = ibis.table({"k": "int64", "i": "int64", "x": "float64", "s": "string", "d": "date"}, name="t")


ENGINES = pytest.mark.parametrize("engine", ["polars", "spark"])


def both(target, query) -> list[list[tuple]]:
    """DuckDB's rows and the engine's, each value as the model compares it: one
    zero (`canonical`), and one NaN, equal to itself."""
    return engine_rows({"t": ROWS}, query, ("duckdb", target), canon=True)


@ENGINES
@pytest.mark.parametrize("c", ["i", "x", "s", "d"])
def test_mode_is_the_smallest_most_frequent_value(target, c):
    duck, got = both(target, T.group_by("k").aggregate(m=T[c].mode()).order_by("k"))
    assert got == duck


@ENGINES
def test_mode_of_an_expression(target):
    duck, got = both(target, T.group_by("k").aggregate(m=(T.i % 3).mode()).order_by("k"))
    assert got == duck


@ENGINES
@pytest.mark.parametrize("q", ["0", "0.001", "0.25", "0.333", "0.5", "0.75", "0.999", "1"])
def test_quantile_disc_is_the_value_at_n_q(target, q):
    sql = (
        f"SELECT k, quantile_disc(i, {q}) AS qi, quantile_disc(x, {q}) AS qx, "
        f"quantile_disc(s, {q}) AS qs, quantile_disc(d, {q}) AS qd FROM t GROUP BY k ORDER BY k"
    )
    duck, got = both(target, sql)
    assert got == duck


@ENGINES
@pytest.mark.parametrize(("q", "want"), [("0.5", 10), ("0.500000000000000001", 20)])
def test_quantile_disc_reads_its_fraction_exactly(target, q, want):
    """`⌈2·q⌉` is 1 at q = 0.5 and 2 just above it, where a double reads
    both as 0.5 (#3736): Lean and the engine take rank 1 and 2."""
    con = connect()
    put_table(con, "t", pa.table({"i": pa.array([10, 20], pa.int64())}))
    plan = plan_json(con, f"SELECT quantile_disc(i, {q}) AS q FROM t")
    assert lean_values(json.dumps(inline_tables(json.loads(plan), {"t": [(10,), (20,)]}))) == [
        (want,)
    ]
    assert run_plan(con, written_plan(plan), target).column("q").to_pylist() == [want]


@ENGINES
def test_integers_past_two_to_the_53_stay_exact(target):
    # `quantile` and `percentile_disc` would read 2^62 + 1 as a double, 2^62.
    _, got = both(target, "SELECT quantile_disc(i, 1) AS q FROM t WHERE i > 0")
    assert got == [(2**62 + 3,)]


@ENGINES
def test_mode_sorted_by_another_column_is_refused(target):
    con = connect()
    put_table(con, "t", ROWS)
    plan = written_plan(plan_json(con, "SELECT mode(i ORDER BY x) AS m FROM t"))
    with pytest.raises(Unsupported, match="sorted by anything but its own value"):
        run_plan(con, plan, target)


@pytest.mark.parametrize("engine", ["polars"])
def test_a_fraction_past_18_decimals_is_refused(engine):
    # Its index `n·numerator` could leave Int128.
    con = connect()
    put_table(con, "t", ROWS)
    sql = "SELECT quantile_disc(i, 0.1234567890123456789) AS q FROM t"
    plan = written_plan(plan_json(con, sql))
    with pytest.raises(Unsupported, match="at most 18 decimals"):
        run_plan(con, plan, engine)


@ENGINES
@pytest.mark.parametrize("q", ["0", "0.5", "1"])
def test_quantile_disc_of_a_group_a_filter_empties_is_null(target, q):
    """A group with values, none of which the `FILTER` keeps, has none (#2824, ruling 369)."""
    sql = (
        f"SELECT k, quantile_disc(i, {q}) FILTER (WHERE k % 2 = 0 AND i > 0) AS qi, "
        f"quantile_disc(x, {q}) FILTER (WHERE k % 2 = 0 AND i > 0) AS qx "
        "FROM t GROUP BY k ORDER BY k"
    )
    duck, got = both(target, sql)
    assert got == duck
    assert any(r[1] is None and r[2] is None for r in got)
    assert any(r[1] is not None for r in got)


@ENGINES
def test_mode_sorted_descending_is_refused(target):
    con = connect()
    put_table(con, "t", ROWS)
    plan = written_plan(plan_json(con, "SELECT mode(i ORDER BY i DESC) AS m FROM t"))
    with pytest.raises(Unsupported, match="sorted by anything but its own value"):
        run_plan(con, plan, target)
