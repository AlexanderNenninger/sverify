"""Ibis window, interval and logarithm forms where the producer gave a
value Ibis on DuckDB doesn't, or crashed (#4352): each case asserts Ibis on
DuckDB, at the versions `uv.lock` pins, beside the frontend's value or
refusal."""

import datetime as dt

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.plan_json import ProducerUnsupported

pytestmark = pytest.mark.backend("duckdb")


def ibis_on_duckdb(build, **tables: pa.Table) -> list[dict]:
    t = {k: ibis.memtable(v) for k, v in tables.items()}
    return ibis.duckdb.connect().execute(build(**t)).to_dict("records")


def frontend(build, **tables: pa.Table) -> list[dict]:
    con = sv.connect()
    for k, v in tables.items():
        con.put(k, v)
    report = sv.verify(build(**{k: con.table(k) for k in tables}), on_inferred="ignore")
    return report.run(con, "duckdb", unverified=True).to_pylist()


def test_a_float_base_of_log_is_a_quotient_of_logarithms():
    """M47: Ibis writes `log(2.0)` as `LN(x) / LN(2.0)`; it crashed as `log2.0`."""
    t = pa.table({"a": [1.0, 2.0, 3.0]})

    def build(t):
        return t.select(x=t.a.log(2.0), y=t.a.log(10.0))

    assert frontend(build, t=t) == ibis_on_duckdb(build, t=t)


def test_an_aggregate_over_several_quantiles_reads_their_relation():
    """M44: an aggregate over one with `quantile([q1, q2])` rewrote the inner
    relation, and refused its columns as from outside its input."""
    t = pa.table({"g": [1, 1, 2, 2], "v": [1.0, 2.0, 3.0, 4.0]})

    def build(t):
        inner = t.group_by("g").aggregate(q=t.v.quantile([0.25, 0.75]))
        return inner.aggregate(c=inner.q.length().sum(), s=inner.g.sum())

    assert frontend(build, t=t) == ibis_on_duckdb(build, t=t) == [{"c": 4, "s": 3}]


W = ibis.table(
    {"k": "int64", "v": "int64", "ts": "timestamp", "d": "date", "n": "int64", "u": "string"},
    name="w",
)


@pytest.mark.parametrize(
    ("expr", "match"),
    [
        # M36: DuckDB has no `lag(BIGINT, INTERVAL)`; the plan lagged one row.
        (W.select(x=W.v.lag(ibis.interval(days=1)).over(order_by=W.ts)), "lag by an offset"),
        # M46: a column's offset crashed in the checker.
        (W.select(x=W.v.lag(W.k).over(order_by=W.k)), "lag by an offset"),
        # M37: DuckDB can't subtract an interval from a number; the plan read
        # one day as microseconds of the key.
        (
            W.select(
                x=W.v.sum().over(ibis.range_window(preceding=ibis.interval(days=1), order_by=W.k))
            ),
            "date or timestamp sort key",
        ),
        # M41: Ibis's DuckDB compiler raises KeyError 'W'.
        (W.select(x=W.d + W.n.cast("interval('W')")), r'as_interval\("W"\)'),
        # M48: a unit from a column crashed with an AttributeError.
        (W.select(x=W.d.delta(W.d, unit=W.u)), "delta whose unit comes from a column"),
    ],
)
def test_forms_ibis_on_duckdb_does_not_run_are_refused(expr, match):
    with pytest.raises(ProducerUnsupported, match=match):
        sv.verify(expr)


def test_what_ibis_on_duckdb_does_with_the_refused_forms():
    """The other side of the refusals above, where Ibis on DuckDB raises."""
    w = pa.table({"k": [1, 2], "v": [10, 20], "d": [dt.date(2024, 1, 1)] * 2, "n": [1, 2]})
    for build in (
        lambda w: w.select(
            x=w.v.sum().over(ibis.range_window(preceding=ibis.interval(days=1), order_by=w.k))
        ),
        lambda w: w.select(x=w.d + w.n.cast("interval('W')")),
    ):
        with pytest.raises(Exception):  # noqa: B017, PT011  (a Binder error, a KeyError)
            ibis_on_duckdb(build, w=w)
