"""An Ibis output column that holds an interval (#6739): the plan computes one as its
microseconds, and a run returned that integer in a proved report. Only the time between two
timestamps comes back as an interval, on every engine."""

import datetime as dt
import warnings

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import _base
from sverify.io import DeltaSink, StaticSource

T = ibis.table({"id": "int64", "k": "int64", "a": "timestamp(6)", "b": "timestamp(6)"}, name="t")
SCHEMA = T.schema().to_pyarrow()
THREE = ibis.interval(days=3)
GAP = T.b - T.a
STEP = T.select("id", z=GAP)
WITH = T.mutate(z=THREE)
REFUSED = (
    "an output column that holds an interval, z, is not supported .*; select a number of one unit"
)

INTEGERS = {
    "a constant": T.select(z=THREE),
    "a count": T.select(z=T.k.as_interval("D")),
    "dates": T.select(z=T.b.date() - T.a.date()),
    "a CASE": T.select(z=ibis.ifelse(T.id > 1, THREE, ibis.interval(days=1))),
    "a CASE with a gap": T.select(z=ibis.ifelse(T.id > 1, GAP, ibis.interval(seconds=1))),
    "a window": WITH.select(z=_.z.max().over(ibis.window(group_by="k"))),
    "a list": WITH.agg(z=WITH.z.collect()),
    "a list by key": WITH.group_by("k").agg(z=WITH.z.collect()),
    "a list of gaps": STEP.agg(z=STEP.z.collect()),
    "a mapped list": T.select(z=ibis.array([1, 2]).map(lambda _i: THREE)),
    "a step": WITH.filter(_.id > 1).select("id", "z"),
    "a union": STEP.union(T.select("id", z=ibis.interval(seconds=3))),
    "a join": T.join(T.select("id", z=THREE), "id").select("id", "z"),
}


@pytest.mark.parametrize("query", INTEGERS.values(), ids=INTEGERS)
def test_an_interval_that_a_run_returns_as_an_integer_is_refused(query):
    with pytest.raises(UnsupportedError, match=REFUSED):
        sv.verify(query)


NOON = dt.datetime(2024, 1, 1, 12)
DAYS, HOURS = dt.timedelta(days=3), dt.timedelta(hours=5)
ROWS = [
    {"id": 1, "k": 1, "a": NOON, "b": NOON + DAYS},
    {"id": 2, "k": 1, "a": None, "b": NOON},
    {"id": 3, "k": 2, "a": NOON, "b": NOON + HOURS},
]
GAPS = {
    "a gap": (STEP, {1: DAYS, 2: None, 3: HOURS}),
    "nullif": (
        T.select("id", z=GAP.nullif(ibis.interval(seconds=18000))),
        {1: DAYS, 2: None, 3: None},
    ),
    "a window": (
        T.select("id", z=GAP.max().over(ibis.window(group_by="k"))),
        {1: DAYS, 2: DAYS, 3: HOURS},
    ),
    "a filter": (STEP.filter(_.id > 1), {2: None, 3: HOURS}),
    "a union": (STEP.filter(_.id == 1).union(STEP.filter(_.id == 3)), {1: DAYS, 3: HOURS}),
    "a join": (T.join(STEP, "id").select("id", "z"), {1: DAYS, 2: None, 3: HOURS}),
}


def _gap(v):
    """DuckDB's months, days and nanoseconds as Polars's and Spark's time difference."""
    if v is None or isinstance(v, dt.timedelta):
        return v
    assert v.months == 0
    return dt.timedelta(days=v.days, microseconds=v.nanoseconds // 1000)


@pytest.mark.parametrize("rows", [ROWS, []], ids=["rows", "empty"])
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("query, want", GAPS.values(), ids=GAPS)
def test_the_time_between_timestamps_comes_back_as_an_interval(query, want, engine, rows, target):
    con = sv.connect("duckdb" if engine == "spark" else engine)
    con.put("t", pa.Table.from_pylist(rows, schema=SCHEMA))
    out = sv.verify(query).run(con, target, unverified=True)
    kind = out.schema.field("z").type
    assert pa.types.is_interval(kind) or pa.types.is_duration(kind)
    assert {r["id"]: _gap(r["z"]) for r in out.to_pylist()} == (want if rows else {})


def test_a_long_pipeline_keeps_the_time_between_timestamps():
    q = STEP
    for _i in range(400):
        q = q.mutate(id=q.id)
    assert sv.verify(q).verdict == "proved"


def test_an_interval_that_is_no_output_is_still_read():
    con = sv.connect("duckdb")
    con.put("t", pa.Table.from_pylist(ROWS, schema=SCHEMA))
    q = WITH.select("id", later=_.a + _.z)
    got = {r["id"]: r["later"] for r in sv.verify(q).run(con, unverified=True).to_pylist()}
    assert got == {1: NOON + DAYS, 2: None, 3: NOON + DAYS}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_table_that_stored_the_integers_stops_and_keeps_its_rows(engine, tmp_path, monkeypatch):
    """As sverify wrote it before the refusal; the message comes again on each refresh, until
    the query gives a number."""

    def waits(t):
        return t.select("id", z=t.k.as_interval("D"))

    def node(rows, body=waits):
        source = StaticSource(pa.Table.from_pylist(rows, schema=SCHEMA), name="t")
        bounded = sv.transform(requires={"t": [_.k.between(0, 9)]})(body)
        return bounded(source).write(DeltaSink(str(tmp_path / "out")))

    def stored():
        table = DeltaTable(str(tmp_path / "out"))
        rows = table.to_pyarrow_table().to_pylist()
        return table.version(), {r["id"]: r["z"] for r in rows}

    day = 86_400_000_000
    with monkeypatch.context() as before:
        before.setattr(_base, "_refuse_integer_intervals", lambda op: None)
        node(ROWS[:2]).refresh(engine=engine)
    was = stored()
    assert was[1] == {1: day, 2: day}
    for _again in range(2):
        with pytest.raises(UnsupportedError, match=REFUSED):
            node(ROWS).refresh(engine=engine)
        assert stored() == was

    def days(t):
        return t.select("id", z=t.k)

    days.__name__ = "waits"  # the same node, its query changed

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        node(ROWS, days).refresh(engine=engine)
    assert stored()[1] == {1: 1, 2: 1, 3: 2}


COLLECTED = {
    "a gap": GAP,
    "a filtered gap": ibis.cases((T.k > 1, GAP)),
    "minus a gap": -GAP,
    "nullif": GAP.nullif(ibis.interval(seconds=5)),
    "a window": GAP.max().over(ibis.window(group_by="k")),
}
LISTS = {
    "length": lambda z: z.group_by("k").agg(l=_.z.collect()).select("k", n=_.l.length()),
    "in one step": lambda z: z.group_by("k").agg(n=_.z.collect().length()),
    "where": lambda z: z.group_by("k").agg(n=z.z.collect(where=z.id > 1).length()),
    "an element": lambda z: z.group_by("k").agg(l=_.z.collect()).select("k", n=_.l[0].isnull()),
    "unused": lambda z: z.group_by("k").agg(l=_.z.collect(), n=_.count()).select("k", "n"),
}


@pytest.mark.parametrize("use", LISTS.values(), ids=LISTS)
@pytest.mark.parametrize("value", COLLECTED.values(), ids=COLLECTED)
def test_a_list_of_times_between_timestamps_is_refused(value, use):
    """#6744: it was proved, and DuckDB and Spark stopped with a type error."""
    with pytest.raises(UnsupportedError, match=r"collect of the time between two .*b\.delta\(a"):
        sv.verify(use(T.mutate(z=value)))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("rows", [ROWS, []], ids=["rows", "empty"])
@pytest.mark.parametrize(
    "value", [T.b.date() - T.a.date(), T.b.delta(T.a, unit="second")], ids=["dates", "seconds"]
)
def test_a_list_of_other_differences_still_runs(value, rows, engine):
    con = sv.connect(engine)
    con.put("t", pa.Table.from_pylist(rows, schema=SCHEMA))
    out = sv.verify(LISTS["length"](T.mutate(z=value))).run(con, engine, unverified=True)
    assert {r["k"]: r["n"] for r in out.to_pylist()} == ({1: 1, 2: 1} if rows else {})
