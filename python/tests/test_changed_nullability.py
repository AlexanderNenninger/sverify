"""A source column and NULL, when the source's schema changes under a running node: a NULL that
the new schema rules out is refused (#6661), and one that it allows reaches the sink (#6662)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PostconditionError, PreconditionError, VerificationError
from sverify.incremental import Changes, IncrementalView, Snapshot, SourceBatch
from sverify.io import DeltaSink, DeltaSource, IcebergSink

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
INT = pa.int64()


Rows = Sequence[Mapping[str, int | None]]


def table(rows: Rows, *names: str, null: tuple[str, ...] = ()) -> pa.Table:
    """`rows` in the INT columns `names`, those in `null` nullable."""
    schema = pa.schema([pa.field(n, INT, n in null) for n in names])
    return pa.table([pa.array([r.get(n) for r in rows], INT) for n in names], schema=schema)


class Given:
    """Versions of a table that the test states, whole or by their change."""

    name = "t"

    def __init__(self, *tables: pa.Table, feed: bool, at: int = 0) -> None:
        self.tables, self.feed, self.at = tables, feed, at

    def schema(self) -> pa.Schema:
        return self.tables[self.at].schema

    def latest(self) -> int:
        return self.at

    def snapshot(self, version: int | None = None) -> Snapshot:
        at = self.at if version is None else version
        return Snapshot(version=at, table=self.tables[at], facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.at if until is None else until
        new = self.tables[end]
        if not self.feed:
            return SourceBatch.from_snapshot(since, end, new, why="no feed")
        change = Changes(inserts=new.slice(self.tables[since].num_rows))
        return SourceBatch(
            start=since, end=end, changes=change, snapshot_facts=[], schema=new.schema
        )


@sv.transform()
def plain(t: Any) -> Any:
    return t.select("id", "x")


@sv.transform()
def unread(t: Any) -> Any:
    return t.select("id")


@sv.transform(ensures=[sv.unique("id")], requires={"t": [sv.unique("id")]})
def contracted(t: Any) -> Any:
    return t.select("id", "x")


@sv.transform(ensures=[_.x.notnull()])
def promised(t: Any) -> Any:
    return t.select("id", "x")


ONE = {"id": 1, "x": 1}
BROKEN = {"id": 2, "x": None}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("feed", [False, True])
@pytest.mark.parametrize("step", [plain, unread, contracted])
def test_a_null_that_the_new_schema_rules_out(engine, step, feed) -> None:
    given = table([ONE], "id", "x"), table([ONE, BROKEN], "id", "x", "more", null=("more",))
    source = Given(*given, feed=feed)
    job = step(source)
    job.refresh(engine=engine)
    before = job.to_arrow()
    source.at = 1
    for _again in range(2):  # refused again, with nothing taken over
        with pytest.raises(PreconditionError, match=r"column 'x' holds 1 NULL\(s\)"):
            job.refresh(engine=engine)
        assert job.to_arrow().equals(before)
    with pytest.raises(PreconditionError, match=r"column 'x' holds 1 NULL\(s\)"):
        step(Given(*given, feed=feed, at=1)).refresh(engine=engine)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("refused", [False, True])
@pytest.mark.parametrize("step", [plain, contracted, promised])
def test_a_column_that_allows_null_before_the_first_refresh(
    tmp_path, engine, refused, step
) -> None:
    """The node was made while `x` was NOT NULL (#6695). `refused`: its first refresh found a
    NULL there, which the source then allowed."""
    ok = {"id": 2, "x": 2}
    source = Given(
        table([ONE, BROKEN if refused else ok], "id", "x"),
        table([ONE, ok], "id", "x", null=("x",)),
        table([ONE, ok, {"id": 3, "x": None}], "id", "x", null=("x",)),
        feed=False,
    )
    job = step(source).write(DeltaSink(tmp_path / "o"))
    if refused:
        with pytest.raises(PreconditionError, match=r"column 'x' holds 1 NULL\(s\)"):
            job.refresh(engine=engine)
    source.at = 1
    job.refresh(engine=engine)
    allows = pa.schema(DeltaTable(tmp_path / "o").schema().to_arrow()).field("x").nullable
    assert allows == (step is not promised)
    source.at = 2
    if step is promised:  # proved while `x` was NOT NULL, and a NULL breaks it
        for again in (lambda: job, lambda: step(source).write(DeltaSink(tmp_path / "o"))):
            with pytest.raises((PreconditionError, PostconditionError, VerificationError)):
                again().refresh(engine=engine)
        assert DeltaTable(tmp_path / "o").to_pyarrow_table()["x"].null_count == 0
        return
    job.refresh(engine=engine)
    step(source).write(DeltaSink(tmp_path / "o")).refresh(engine=engine)
    assert sorted(DeltaTable(tmp_path / "o").to_pyarrow_table()["x"].to_pylist(), key=str) == [
        1,
        2,
        None,
    ]


@sv.transform(requires={"t": [sv.unique("id")]}, ensures=[sv.unique("id"), _.x.notnull()])
def both(t: Any) -> Any:
    return t.select("id", "x")


@sv.transform(requires={"u": [_.x > 0]}, ensures=[_.id.notnull()])
def beside(t: Any, u: Any) -> Any:
    return t.select("id", "x")


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("step", [both, beside])
def test_the_second_proof_reads_the_whole_contract(tmp_path, engine, step) -> None:
    """One of two postconditions falls, which was a raw `TypeError`; and a precondition on a
    table that the query doesn't read, a `ValueError` (#6695)."""
    ok = {"id": 2, "x": 2}
    source = Given(
        table([ONE], "id", "x"),
        table([ONE, ok], "id", "x", null=("x",)),
        table([ONE, ok, {"id": 3, "x": None}], "id", "x", null=("x",)),
        feed=False,
    )
    other = Given(table([ONE, ok, {"id": 3, "x": 3}], "id", "x"), feed=False)
    other.name = "u"
    job = step(source, *([] if step is both else [other])).write(DeltaSink(tmp_path / "o"))
    source.at = 1
    job.refresh(engine=engine)
    schema = pa.schema(DeltaTable(tmp_path / "o").schema().to_arrow())
    assert [schema.field(c).nullable for c in ("id", "x")] == [False, step is not both]
    source.at = 2
    if step is both:
        with pytest.raises((PreconditionError, PostconditionError)):
            job.refresh(engine=engine)
    else:
        job.refresh(engine=engine)
    assert DeltaTable(tmp_path / "o").to_pyarrow_table().num_rows == (2 if step is both else 3)


def hourly(policy: Any) -> Any:
    @sv.transform(
        requires={"t": [sv.arrives_within("ts", "PT1H")]},
        ensures=[sv.unique("hour")],
        on_violation=policy,
    )
    def counts(t: Any) -> Any:
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    return counts


def at(hours: Sequence[float], null: bool) -> pa.Table:
    """A row at each of the `hours`, with a column `x` that may be nullable."""
    day = datetime(2026, 1, 1)
    ts = pa.array([day + timedelta(hours=h) for h in hours], pa.timestamp("us"))
    fields = [pa.field("ts", ts.type, nullable=False), pa.field("x", INT, nullable=null)]
    return pa.table([ts, pa.array([1] * len(hours), INT)], schema=pa.schema(fields))


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("policy", ["error", "quarantine"])
def test_final_buckets_stay_where_an_unread_column_allows_null(tmp_path, engine, policy) -> None:
    """`unique("hour")` still holds, so it isn't checked on every row, which would turn the
    retention off (#6695)."""
    source = Given(at([], False), at([0, 0.5, 3], True), at([0.5, 3], True), feed=False)
    job = hourly(policy)(source).write(DeltaSink(tmp_path / "o"))
    for source.at in (1, 2):  # the second lacks a row of the final bucket
        job.refresh(engine=engine)
    rows = DeltaTable(tmp_path / "o").to_pyarrow_table().sort_by("hour")
    assert rows["n"].to_pylist() == [2, 1]


def test_a_guarantee_on_the_whole_table_that_falls_stops_the_build(tmp_path, monkeypatch) -> None:
    """No known query gets there, so the second proof is replaced by one that fails."""
    fails = sv.verify(ibis.table({"x": "int64"}, name="t"), ensures=[_.x > 0])
    monkeypatch.setattr(
        IncrementalView, "_prove_again", lambda view, _query: (view.guarantees, fails)
    )
    source = Given(at([], False), at([0, 3], True), feed=False)
    job = hourly("error")(source).write(DeltaSink(tmp_path / "o"))
    source.at = 1
    with pytest.raises(VerificationError):
        job.refresh()
    assert not (tmp_path / "o").exists()


@sv.transform(requires={"t": [_.x < 1000]})
def raised(t: Any) -> Any:
    return t.select("id", y=t.x + 1)


def test_the_other_columns_stay_not_null(tmp_path) -> None:
    """The second proof has the node's preconditions: without them, the sum may overflow, and
    no column counts as proved (#6695). They rule a NULL out of `x`, so `y` has none either."""
    source = Given(table([ONE], "id", "x"), table([ONE], "id", "x", null=("x",)), feed=False)
    job = raised(source).write(DeltaSink(tmp_path / "o"))
    source.at = 1
    job.refresh()
    schema = pa.schema(DeltaTable(tmp_path / "o").schema().to_arrow())
    assert [schema.field(c).nullable for c in ("id", "y")] == [False, False]


@sv.transform()
def counted(t: Any) -> Any:
    return t.group_by("g").aggregate(n=t.count())


@sv.transform()
def picked(t: Any) -> Any:
    return t.select("id", "g")


def groups(rows: pa.Table) -> list[Any]:
    return sorted(rows["g"].to_pylist(), key=str)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("step", [picked, counted])
def test_a_null_that_the_new_schema_allows(tmp_path, engine, fmt, step) -> None:
    path = f"{tmp_path}/t"
    if fmt == "iceberg":
        sql = pytest.importorskip("pyiceberg.catalog.sql")
        uri, home = f"sqlite:///{tmp_path}/c.db", f"file://{tmp_path}"
        catalog = sql.SqlCatalog("c", uri=uri, warehouse=home)
        catalog.create_namespace("db")

    def start(out: str) -> Any:
        sink = IcebergSink(catalog, f"db.{out}") if fmt == "iceberg" else DeltaSink(tmp_path / out)
        return step(DeltaSource(path, name="t")).write(sink)

    def stored(out: str) -> pa.Schema:
        if fmt == "iceberg":
            return catalog.load_table(f"db.{out}").schema().as_arrow()
        return pa.schema(DeltaTable(tmp_path / out).schema().to_arrow())

    write_deltalake(path, table([{"id": 0, "g": 1}, {"id": 1, "g": 2}], "id", "g"))
    jobs = {name: start(name) for name in ("running", "restarted")}
    for job in jobs.values():
        job.refresh(engine=engine)
    assert not stored("running").field("g").nullable

    more = [{"id": 0, "g": 1}, {"id": 1, "g": 2}, {"id": 2, "g": None}]
    write_deltalake(
        path, table(more, "id", "g", null=("g",)), mode="overwrite", schema_mode="overwrite"
    )
    jobs["restarted"] = start("restarted")
    for i in range(2):
        for name, job in jobs.items():
            job.refresh(engine=engine)
            assert groups(job.to_arrow()) == [1, 2, *[None] * (1 if step is counted else i + 1)]
            assert stored(name).field("g").nullable
        # What the node still proves, the table still promises.
        nullable = [[f.nullable for f in stored(name)] for name in jobs]
        assert nullable[0] == nullable[1]
        write_deltalake(path, table([{"id": 3, "g": None}], "id", "g", null=("g",)), mode="append")
