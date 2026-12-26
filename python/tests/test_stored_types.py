"""A stored node's table has the types its query states, also for typed NULLs
whose type the plan loses (#5452), and a column keeps its type."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.incremental import IncrementalView
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

TYPES = {
    "s": pa.string(),
    "d": pa.date32(),
    "i": pa.int64(),
    "f": pa.float64(),
    "b": pa.bool_(),
}


def blank(t: Any) -> Any:
    """One typed NULL from each side of a join, so each loses its type."""
    out = t.select("a")
    for name, ty in (("s", "string"), ("d", "date"), ("i", "int64"), ("f", "float64")):
        out = out.join(t.view().select("a", **{name: ibis.null(ty)}), "a")
    return out.join(t.view().select("a", b=ibis.null("boolean")), "a")


def half(t: Any) -> Any:
    """The same over an aggregate, which is recomputed by its groups."""
    n = t.group_by("a").aggregate(n=t.count()).select("a", "n", s=ibis.null("string"))
    return n.join(t.view().select("a", d=ibis.null("date")).distinct(), "a")


def types(path: Path) -> dict[str, pa.DataType]:
    schema = DeltaTable(str(path)).to_pyarrow_table().schema
    return {f.name: f.type for f in schema}


def rows(path: Path) -> list[dict[str, Any]]:
    return sorted(
        DeltaTable(str(path)).to_pyarrow_table().to_pylist(), key=lambda r: (r["a"], r.get("n", 0))
    )


class Job:
    def __init__(self, tmp: Path, node: Any) -> None:
        self.source, self.out, self.node = tmp / "in", tmp / "out", node
        self.add(1, 2)

    def add(self, *ids: int) -> None:
        feed = {"delta.enableChangeDataFeed": "true"}
        table = pa.table({"a": pa.array(ids, pa.int64())})
        write_deltalake(str(self.source), table, mode="append", configuration=feed)

    def start(self) -> Any:
        return self.node(DeltaSource(str(self.source))).write(DeltaSink(str(self.out)))

    def is_as_stated(self) -> bool:
        stated = {n: t for n, t in TYPES.items() if n in types(self.out)}
        return {n: types(self.out)[n] for n in stated} == stated


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("node", [blank, half], ids=lambda f: f.__name__)
def test_a_column_of_typed_nulls_has_its_type_at_every_refresh(
    tmp_path: Path, engine: str, node: Any
) -> None:
    job = Job(tmp_path, sv.transform()(node))
    running = job.start()
    running.refresh(engine=engine)
    first = types(job.out)
    assert job.is_as_stated(), first
    job.add(3)
    running.refresh(engine=engine)
    assert types(job.out) == first
    for ids in ((), (4,), (1,)):  # restarts, without new rows and with some
        if ids:
            job.add(*ids)
        entry = job.start().refresh(engine=engine).nodes[0]
        assert str(entry.started).startswith("resumed"), entry.started
        assert types(job.out) == first
    assert {r["a"] for r in rows(job.out)} == {1, 2, 3, 4}
    assert all(r[n] is None for r in rows(job.out) for n in TYPES if n in r)


# On Spark, 0.12.0 stored no such node: "no Spark type for null".
@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "spark"])
def test_a_table_stored_without_the_types_goes_on(
    tmp_path: Path, engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As 0.12.0 stored it. A stored column keeps its type, since the sink may
    hold rows that nothing gives again, until the node replaces it."""
    job = Job(tmp_path, sv.transform()(blank))
    with monkeypatch.context() as m:
        m.setattr(IncrementalView, "_stated", lambda self, schema, asks: schema)
        job.start().refresh(engine=engine)
    first = types(job.out)
    assert not job.is_as_stated()
    job.add(3)
    running = job.start()
    running.refresh(engine=engine)
    assert types(job.out) == first
    job.add(4)
    running.refresh(engine=engine)
    job.start().refresh(engine=engine)
    assert types(job.out) == first
    assert [r["a"] for r in rows(job.out)] == [1, 2, 3, 4]
    job.node = sv.transform()(lambda t: blank(t).filter(lambda r: r.a > 1))
    job.start().refresh(engine=engine)
    assert job.is_as_stated(), types(job.out)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("ty", "want"),
    [
        ("int8", pa.int8()),
        ("float32", pa.float32()),
        ("decimal(10, 2)", pa.decimal128(10, 2)),
        ("timestamp", pa.timestamp("us")),
        ("timestamp(3)", pa.timestamp("us")),
        ("array<int64>", pa.list_(pa.int64())),
    ],
)
def test_other_types_beside_a_date(tmp_path: Path, engine: str, ty: str, want: Any) -> None:
    """DuckDB gives such a list, and an instant, as a date (reviewer B)."""

    @sv.transform()
    def pair(t: Any) -> Any:
        return t.select("a", p=ibis.null(ty)).join(t.view().select("a", q=ibis.null("date")), "a")

    job = Job(tmp_path, pair)
    for ids in ((), (3,)):
        if ids:
            job.add(*ids)
        job.start().refresh(engine=engine)
        got = types(job.out)
        assert (str(got["p"]).replace("element", "item"), got["q"]) == (str(want), pa.date32())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("ids", [(1, 2), ()], ids=["only NULLs", "no row"])
def test_a_column_that_starts_empty_holds_later_values(
    tmp_path: Path, engine: str, ids: tuple[int, ...]
) -> None:
    """`Report.output` calls a lone NULL an int8 (#5403, reviewer B)."""
    source, out = str(tmp_path / "in"), tmp_path / "out"
    feed = {"delta.enableChangeDataFeed": "true"}

    def add(ids: Any, x: Any) -> None:
        columns = {"a": pa.array(ids, pa.int64()), "x": pa.array(x, pa.int64())}
        write_deltalake(source, pa.table(columns), mode="append", configuration=feed)

    @sv.transform()
    def node(t: Any) -> Any:
        return t.select("a", "x", lone=ibis.null("int64"), either=ibis.coalesce(t.x, t.a))

    def refresh() -> None:
        node(DeltaSource(source)).write(DeltaSink(str(out))).refresh(engine=engine)

    add(ids, [None] * len(ids))
    refresh()
    first = types(out)
    assert first["lone"] == first["x"] == first["either"] == pa.int64()
    add([3], [2**40])
    refresh()
    assert types(out) == first
    assert rows(out)[-1] == {"a": 3, "x": 2**40, "lone": None, "either": 2**40}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("value", "want"), [("o", None), ("coalesce(o, '007')", "007")])
def test_a_typed_null_beside_a_subquery_is_stored_as_text(
    tmp_path: Path, engine: str, value: str, want: Any
) -> None:
    """0.12.2 stores a BIGINT column, with 7 for '007' (#5630)."""
    step = "SELECT a, (SELECT max(a) FROM t) AS n, NULL::VARCHAR AS o FROM t"

    @sv.transform(requires={"t": ["a BETWEEN 0 AND 9"]})
    def node(t: Any) -> Any:
        return sv.sql(f"SELECT a, {value} AS o FROM ({step}) q", tables={"t": t})

    job = Job(tmp_path, node)
    job.start().refresh(engine=engine)
    assert types(job.out)["o"] == pa.string()
    assert [row["o"] for row in rows(job.out)] == [want, want]


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "spark"])
def test_a_time_is_stored_as_the_engine_gives_it(tmp_path: Path, engine: str) -> None:
    """Delta has no such type, so the stated one would stop the refresh."""

    @sv.transform()
    def pair(t: Any) -> Any:
        dates = t.view().select("a", q=ibis.null("date"))
        return t.select("a", p=ibis.null("time")).join(dates, "a")

    job = Job(tmp_path, pair)
    job.start().refresh(engine=engine)
    assert types(job.out)["q"] == pa.date32()


@pytest.mark.parametrize("engine", PROFILED)
def test_values_in_such_a_column_keep_its_type(tmp_path: Path, engine: str) -> None:
    """The user's next version of the node has values where the NULLs were."""
    job = Job(tmp_path, sv.transform()(blank))
    job.start().refresh(engine=engine)
    first = types(job.out)

    @sv.transform()
    def filled(t: Any) -> Any:
        day, one = ibis.literal(date(2026, 11, 3)), ibis.literal(1, "int64")
        return t.select("a", s=ibis.literal("x"), d=day, i=one, f=ibis.literal(0.5), b=t.a > 1)

    job.node = filled
    job.start().refresh(engine=engine)
    assert types(job.out) == first
    assert rows(job.out)[0] == {
        "a": 1,
        "s": "x",
        "d": date(2026, 11, 3),
        "i": 1,
        "f": 0.5,
        "b": False,
    }


def test_a_column_that_has_values_is_cast() -> None:
    from sverify.incremental import fitted

    table = pa.table({"x": pa.array([1, None], pa.int32()), "y": pa.nulls(2, pa.int64())})
    schema = pa.schema([("p", pa.int64()), ("q", pa.timestamp("us"))])
    assert fitted(table, schema).to_pylist() == [{"p": 1, "q": None}, {"p": None, "q": None}]
    wrong = pa.table({"y": pa.array([1], pa.int64())})
    with pytest.raises(pa.ArrowException):
        fitted(wrong, pa.schema([("d", pa.date32())]))


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "spark"])  # Spark refused it
@pytest.mark.parametrize(
    ("left", "right"),
    [("float64", "boolean"), ("timestamp", "decimal(10, 2)"), ("boolean", "string")],
)
def test_a_pair_stored_without_its_types_resumes(
    tmp_path: Path, engine: str, left: str, right: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0.12.0 stored both as int64 on Polars, which Delta's merge doesn't
    compare with these types (reviewer B)."""

    @sv.transform()
    def pair(t: Any) -> Any:
        return t.select("a", p=ibis.null(left)).join(t.view().select("a", q=ibis.null(right)), "a")

    job = Job(tmp_path, pair)
    with monkeypatch.context() as m:
        m.setattr(IncrementalView, "_stated", lambda self, schema, asks: schema)
        job.start().refresh(engine=engine)
    first = types(job.out)
    for more in (3, 4):  # each by a new process
        job.add(more)
        assert str(job.start().refresh(engine=engine).nodes[0].started).startswith("resumed")
        assert types(job.out) == first
    assert [r["a"] for r in rows(job.out)] == [1, 2, 3, 4]
