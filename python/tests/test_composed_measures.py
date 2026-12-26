"""Window functions and measures an engine's writer composes by hand give the reference's rows.

`Lowering.<engine>Renderings` names them (ruling 576): the lowering has no entry for a window
function or an aggregate, so no theorem speaks of what the writer writes. Each case runs on
every engine that has one, against `Rel.eval`, over ties, NULLs, empty groups and frames, NaN and
both zeros."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._lean_eval import decode_double, inline_tables, lean_values
from sverify.engine import connect, put_table, run_plan, written_plan

NAN, INF = math.nan, math.inf
R = ibis.table(
    {"i": "int64", "g": "int64", "t": "int64", "x": "int64", "f": "float64", "s": "string",
     "b": "boolean"},
    name="r",
)  # fmt: skip
#: Partitions of five rows (ties and NULLs in `t`), three (every value NULL, one `t`), one and two.
ROWS = [
    (0, 1, 1, 5, NAN, "b", True), (1, 1, 1, None, 0.0, None, None), (2, 1, 2, 5, -0.0, "a", False),
    (3, 1, None, -3, INF, "a", True), (4, 1, 4, 7, NAN, "", None),
    (5, 2, 3, None, None, None, None), (6, 2, 3, None, None, None, None),
    (7, 2, 3, None, None, None, None), (8, 3, None, 2**62, 1.5, "é", False),
    (9, None, 0, 12, 0.0, "z", True), (10, None, 9, 10, 0.0, "z", True),
]  # fmt: skip
TABLE = pa.table(
    {n: pa.array(c, t) for n, c, t in zip(
        R.columns, zip(*ROWS, strict=True),
        (pa.int64(), pa.int64(), pa.int64(), pa.int64(), pa.float64(), pa.string(), pa.bool_()),
        strict=True)}
)  # fmt: skip


def _over(value: Callable[[Any], Any], **frame: Any) -> ibis.Table:
    """`value` over the partitions by `g`, ordered by `t` and the unique `i`."""
    w = ibis.window(group_by=R.g, order_by=[R.t, R.i], **frame)
    return R.select("i", o=value(R).over(w))


def _peers(value: Callable[[Any], Any]) -> ibis.Table:
    """`value` over the partitions by `g`, ordered by `t` alone, whose ties are peers."""
    return R.select("i", o=value(R).over(ibis.window(group_by=R.g, order_by=R.t)))


def _group(**measures: Any) -> ibis.Table:
    return R.group_by("g").aggregate(**measures)


FRAME = {"preceding": 1, "following": 1}
#: Ibis has no `DISTINCT` but `nunique`, so the others are SQL.
CASES: dict[str, ibis.Table | str] = {
    "row_number": _over(lambda r: ibis.row_number()),
    "rank": _peers(lambda r: ibis.rank()),
    "dense_rank": _peers(lambda r: ibis.dense_rank()),
    "percent_rank": _peers(lambda r: ibis.percent_rank()),
    "cume_dist": _peers(lambda r: ibis.cume_dist()),
    "ntile": _over(lambda r: ibis.ntile(3)),
    "ntile of more buckets than rows": _over(lambda r: ibis.ntile(9)),
    "lag 0": _over(lambda r: r.x.lag(0)),
    "lead 0": _over(lambda r: r.x.lead(0)),
    "first_value": _over(lambda r: r.x.first(include_null=True), **FRAME),
    "last_value": _over(lambda r: r.x.last(include_null=True), **FRAME),
    "nth_value": _over(lambda r: r.x.nth(1), preceding=None, following=0),
    "count over a frame": _over(lambda r: r.x.count(), **FRAME),
    "sum over a frame": _over(lambda r: r.i.sum(), **FRAME),
    "sums": _group(o=_.x.sum(), p=_.i.sum()),
    "min and max over a frame": _over(lambda r: r.s.max(), **FRAME),
    "a boolean's min over a frame": _over(lambda r: r.b.min(), **FRAME),
    "a boolean's max over a frame": _over(lambda r: r.b.max(), **FRAME),
    "a boolean's min and max": _group(o=_.b.min(), p=_.b.max()),
    "any and all": _group(o=_.b.any(), p=_.b.all()),
    "a filter": _group(o=_.x.count(where=_.t > 1), p=_.x.min(where=_.b), q=_.s.max(where=_.x > 5)),
    "a filter that keeps no row": _group(o=_.x.count(where=_.t > 99), p=_.x.max(where=_.t > 99)),
    "count distinct": _group(o=_.x.nunique(), p=_.s.nunique()),
    "count distinct of doubles": _group(o=_.f.nunique()),
    "distinct values": "SELECT g, SUM(DISTINCT x) AS o, MIN(DISTINCT s) AS p FROM r GROUP BY g",
    "distinct doubles": "SELECT g, MAX(DISTINCT f) AS o FROM r GROUP BY g",
    "bits": _group(o=_.x.bit_and(), p=_.x.bit_or(), q=_.x.bit_xor()),
    "array_agg": _group(o=_.x.collect(order_by=_.i)),
    "string_agg": _group(o=_.s.group_concat("|", order_by=_.i)),
    "first and last": _group(o=_.x.first(order_by=_.i), p=_.s.last(order_by=_.i)),
}


def _rows(engine: str, report: Any) -> list[tuple]:
    if engine == "spark":
        import spark_session

        spark_session.put_tables({"r": TABLE})
        return spark_session.query(report.to_sql("spark"))
    con = connect()
    put_table(con, "r", TABLE)
    plan = written_plan(report.internal_plan)
    return [tuple(r.values()) for r in run_plan(con, plan, engine).to_pylist()]


def _key(row: tuple) -> str:
    return repr(tuple(list(v) if isinstance(v, (list, tuple)) else v for v in row))


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_composition_gives_the_references_rows(engine: str, case: str) -> None:
    query = CASES[case]
    tables = {"r": R} if isinstance(query, str) else None
    report = sv.verify(query, tables=tables, counterexamples=0)
    assert report.internal_plan is not None
    plan = json.loads(written_plan(report.internal_plan))
    got = _rows(engine, report)
    floats = [any(isinstance(v, float) for v in column) for column in zip(*got, strict=True)]
    want = [
        tuple(
            decode_double(v) if f and v is not None else v for v, f in zip(r, floats, strict=True)
        )
        for r in lean_values(json.dumps(inline_tables(plan, {"r": ROWS})), codes=True)
    ]
    assert sorted(map(_key, got)) == sorted(map(_key, want))


def test_every_window_and_measure_rendering_is_run() -> None:
    """A rendering that names this module has a case above for its function."""
    from sverify.engine import run_checker

    code, out, err = run_checker(("--lowering-table",), "")
    assert code == 0, err
    runs = {
        "WinFn.rowNumber": "row_number", "WinFn.rank": "rank", "WinFn.denseRank": "dense_rank",
        "WinFn.percentRank": "percent_rank", "WinFn.cumeDist": "cume_dist", "WinFn.ntile": "ntile",
        "WinFn.lag": "lag 0", "WinFn.lead": "lead 0", "WinFn.agg": "count over a frame",
        "WinFn.firstValue": "first_value", "WinFn.lastValue": "last_value",
        "WinFn.nthValue": "nth_value", "AggFn.sum": "sums", "AggFn.min": "a boolean's min and max",
        "AggFn.max": "a boolean's min and max", "AggFn.bit": "bits", "AggFn.collect": "array_agg",
        "AggFn.concat": "string_agg", "AggFn.pick": "first and last", "Measure.filter": "a filter",
        "Measure.countDistinct": "count distinct of doubles", "Measure.distinct": "distinct values",
    }  # fmt: skip
    assert set(runs.values()) <= CASES.keys()
    for engine in PROFILED:
        rows = json.loads(out)[f"{engine}_renderings"]
        beyond = ("WinFn.", "AggFn.", "Measure.")
        apart = {"AggFn.quantile"}  # `test_quantile_mode.py`
        named = {r["construct"] for r in rows if r["construct"].startswith(beyond)} - apart
        assert named <= runs.keys(), engine


T = ibis.table({"g": "int64", "x": "int64", "y": "int64", "f": "float64", "h": "float64"}, name="t")
#: The aggregates the rows of an engine's profile judge (`Lowering.<engine>Judged`).
JUDGED: dict[str, list[Any]] = {
    "AggFn.sum": [T.x.sum()],
    "AggFn.fsum": [T.f.sum()],
    "AggFn.avg": [T.f.mean()],
    "AggFn.iavg": ["SELECT g, AVG(x) AS o FROM t GROUP BY g ORDER BY g"],
    "AggFn.var": [T.f.var(), T.f.var(how="pop"), T.f.std(), T.f.std(how="pop")],
    "AggFn.cov": [T.f.cov(T.h), T.f.cov(T.h, how="pop")],
    "AggFn.corr": [T.f.corr(T.h)],
    "AggFn.quantile": [T.f.quantile(0.5), T.f.quantile(0.3)],
    "AggFn.mode": [T.x.mode()],
}


@pytest.mark.parametrize("bounded", [False, True])
@pytest.mark.parametrize("engine", PROFILED)
def test_a_judged_aggregate_is_tested(engine: str, bounded: bool) -> None:
    """Ruling 576, D2: every plan that calls an aggregate judged by its rows reads one that is
    tested, beside an `ORDER BY` whose row is proved too, and where bounds on the data rule every
    raise out. Otherwise the aggregate belongs in another list."""
    from sverify.engine import run_checker

    code, out, err = run_checker(("--lowering-table",), "")
    assert code == 0, err
    judged = json.loads(out)[f"{engine}_own"]["judged"]
    assert not set(judged) - JUDGED.keys(), "no example"
    small = [c.between(-1000, 1000) & c.notnull() for c in (T.x, T.y, T.f, T.h)]
    requires = {"t": [*small, sv.max_rows(1000)]} if bounded else {}
    proved = []
    for construct in judged:
        for value in JUDGED[construct]:
            queries = [value]
            if not isinstance(value, str):
                grouped = T.group_by("g").aggregate(o=value)
                queries = [T.aggregate(o=value), grouped, grouped.order_by("g")]
            for query in queries:
                tables = {"t": T} if isinstance(query, str) else None
                report = sv.verify(query, tables=tables, requires=requires, counterexamples=0)
                if (route := report.route(engine)).evidence == "proved":
                    proved.append((construct, str(value)[-60:], route.why))
    assert not proved
