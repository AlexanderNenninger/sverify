"""A column and NULL, when the schema of a source or a rule of the node changes: a NULL that
the new schema rules out is refused (#6661), and one that it allows reaches the sink (#6662)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, cast

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PostconditionError, PreconditionError, VerificationError
from sverify.incremental import Changes, IncrementalView, Snapshot, SourceBatch
from sverify.io import DeltaSink, DeltaSource, IcebergSink, IcebergSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
INT = pa.int64()


Rows = Sequence[Mapping[str, int | None]]


class Lake:
    """A folder of `fmt` tables, one sink each, read back without sverify."""

    def __init__(self, fmt: str, home: Any) -> None:
        self.home, self.catalog = home, cast(Any, None)
        if fmt == "iceberg":
            sql = pytest.importorskip("pyiceberg.catalog.sql")
            uri = f"sqlite:///{home}/c.db"
            self.catalog = sql.SqlCatalog("c", uri=uri, warehouse=f"file://{home}")
            self.catalog.create_namespace("db")

    def sink(self, name: str) -> Any:
        if self.catalog is None:
            return DeltaSink(self.home / name)
        return IcebergSink(self.catalog, f"db.{name}")

    def schema(self, name: str) -> pa.Schema:
        if self.catalog is None:
            return pa.schema(DeltaTable(self.home / name).schema().to_arrow())
        return self.catalog.load_table(f"db.{name}").schema().as_arrow()

    def rows(self, name: str) -> pa.Table:
        if self.catalog is None:
            return DeltaTable(self.home / name).to_pyarrow_table()
        return self.catalog.load_table(f"db.{name}").scan().to_arrow()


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
    path, lake = f"{tmp_path}/t", Lake(fmt, tmp_path)

    def start(out: str) -> Any:
        return step(DeltaSource(path, name="t")).write(lake.sink(out))

    write_deltalake(path, table([{"id": 0, "g": 1}, {"id": 1, "g": 2}], "id", "g"))
    jobs = {name: start(name) for name in ("running", "restarted")}
    for job in jobs.values():
        job.refresh(engine=engine)
    assert not lake.schema("running").field("g").nullable

    more = [{"id": 0, "g": 1}, {"id": 1, "g": 2}, {"id": 2, "g": None}]
    write_deltalake(
        path, table(more, "id", "g", null=("g",)), mode="overwrite", schema_mode="overwrite"
    )
    jobs["restarted"] = start("restarted")
    for i in range(2):
        for name, job in jobs.items():
            job.refresh(engine=engine)
            assert groups(job.to_arrow()) == [1, 2, *[None] * (1 if step is counted else i + 1)]
            assert lake.schema(name).field("g").nullable
        # What the node still proves, the table still promises.
        nullable = [[f.nullable for f in lake.schema(name)] for name in jobs]
        assert nullable[0] == nullable[1]
        write_deltalake(path, table([{"id": 3, "g": None}], "id", "g", null=("g",)), mode="append")


def amounts(rule: Any) -> Any:
    return sv.transform(requires={"t": [rule]})(lambda t: t.select("id", "x"))


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("quiet", [False, True], ids=["with a NULL", "before the NULL"])
def test_a_rule_that_is_dropped_allows_null(tmp_path, engine, fmt, quiet) -> None:
    """The rule ruled a NULL out of the sink's column. Without it, the column allows one no
    later than a row has it, and a rule that rules it out again needs the rows corrected (#6762)."""
    path, lake = f"{tmp_path}/t", Lake(fmt, tmp_path)

    def job(rule: Any) -> Any:
        return amounts(rule)(DeltaSource(path, name="t")).write(lake.sink("o"))

    def stored() -> tuple[bool, list[Any]]:
        """Whether the column allows NULL, and its values."""
        values = lake.rows("o")["x"].to_pylist()
        return lake.schema("o").field("x").nullable, sorted(values, key=str)

    def add(*rows: Mapping[str, int | None]) -> None:
        write_deltalake(path, table(rows, "id", "x", null=("x",)), mode="append")

    add(ONE)
    job(_.x >= 0).refresh(engine=engine)
    assert stored() == (False, [1])
    loose = job(_.id > 0)
    if quiet:
        loose.refresh(engine=engine)
        assert stored()[1] == [1]
    add(BROKEN)
    loose.refresh(engine=engine)
    assert stored() == (True, [1, None])
    add({"id": 3, "x": 3})
    job(_.id > 0).refresh(engine=engine)
    assert stored() == (True, [1, 3, None])

    with pytest.raises(PreconditionError):
        job(_.x >= 0).refresh(engine=engine)
    assert stored() == (True, [1, 3, None])
    DeltaTable(path).delete("x is null")
    job(_.x >= 0).refresh(engine=engine)
    assert stored()[1] == [1, 3]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_write_that_stops_after_the_column_allows_null(tmp_path, monkeypatch, engine) -> None:
    """delta-rs widens the column in a commit of its own. The next refresh goes on from there."""
    path = f"{tmp_path}/t"
    write_deltalake(path, table([ONE], "id", "x", null=("x",)))

    def job(rule: Any) -> Any:
        return amounts(rule)(DeltaSource(path, name="t")).write(DeltaSink(tmp_path / "o"))

    job(_.x >= 0).refresh(engine=engine)
    write_deltalake(path, table([BROKEN], "id", "x", null=("x",)), mode="append")

    def stop(*_a: Any) -> None:
        raise OSError("stopped")

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_check", stop)
        with pytest.raises(OSError, match="stopped"):
            job(_.id > 0).refresh(engine=engine)
    assert DeltaTable(tmp_path / "o").to_pyarrow_table().num_rows == 1
    out = job(_.id > 0).refresh(engine=engine)
    assert out.nodes[0].write.mode == "merge"  # resumed, not computed again
    stored = DeltaTable(tmp_path / "o").to_pyarrow_table()["x"].to_pylist()
    assert sorted(stored, key=str) == [1, None]


def test_an_identifier_field_stays_required(tmp_path) -> None:
    """Another writer made the column an identifier. Without the rule, rows are still written,
    and a NULL there stops the write."""
    path, lake = f"{tmp_path}/t", Lake("iceberg", tmp_path)

    def job(rule: Any) -> Any:
        return amounts(rule)(DeltaSource(path, name="t")).write(lake.sink("o"))

    write_deltalake(path, table([ONE], "id", "x", null=("x",)))
    job(_.x >= 0).refresh()
    with lake.catalog.load_table("db.o").update_schema() as update:
        update.set_identifier_fields("x")
    write_deltalake(path, table([{"id": 3, "x": 3}], "id", "x", null=("x",)), mode="append")
    job(_.id > 0).refresh()
    write_deltalake(path, table([BROKEN], "id", "x", null=("x",)), mode="append")
    with pytest.raises(ValueError, match="Mismatch in fields"):
        job(_.id > 0).refresh()
    assert not lake.schema("o").field("x").nullable
    assert sorted(lake.rows("o")["x"].to_pylist()) == [1, 3]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("chained", [True, False], ids=["chained", "own source"])
def test_a_null_of_a_deleted_row_does_not_stop_a_stricter_rule(
    tmp_path, engine, fmt, chained
) -> None:
    """#6777: Iceberg keeps a deleted row in its data file. The sink looks there for the rows
    to delete, and read all as `NOT NULL` once a rule said so: every refresh stopped."""
    lake, given = Lake(fmt, tmp_path), tmp_path / "t"

    def job(*rule: Any) -> list[Any]:
        """The node and one that reads its table, as a process that starts makes them."""
        keep = sv.transform(requires={"t": [_.id > 0, *rule]})(lambda t: t.select("id", "x"))
        first = keep(DeltaSource(given, name="t")).write(lake.sink("first"))
        if chained:
            read = first
        else:
            first.refresh(engine=engine)
            read = (
                DeltaSource(tmp_path / "first", name="first")
                if fmt == "delta"
                else IcebergSource(lake.catalog, "db.first", name="first")
            )
        second = sv.transform(requires={"t": [_.id > 0, *rule]})(lambda t: t.select("id", "x"))
        return [first, second(read).write(lake.sink("second"))]

    def refresh(nodes: list[Any]) -> list[str]:
        return [n.refresh(engine=engine).nodes[-1].write.mode for n in nodes]

    def write(rows: Rows, mode: Any) -> None:
        write_deltalake(given, table(rows, "id", "x", null=("x",)), mode=mode)

    write([ONE, {"id": 2, "x": 2}, {"id": 3, "x": None}, {"id": 4, "x": None}], "append")
    loose = job()
    refresh(loose)
    write([ONE, {"id": 2, "x": 2}, {"id": 3, "x": 7}], "overwrite")
    refresh(loose)
    DeltaTable(given).delete("id = 2")
    strict = job(_.x >= 0)
    refresh(strict)
    for name in ("first", "second"):
        assert sorted(lake.rows(name).to_pylist(), key=str) == [ONE, {"id": 3, "x": 7}]
    assert refresh(strict) == ["skipped", "skipped"]
    DeltaTable(given).delete("id = 1")
    write([{"id": 5, "x": 5}], "append")
    refresh(strict)
    for name in ("first", "second"):
        assert sorted(lake.rows(name).to_pylist(), key=str) == [
            {"id": 3, "x": 7},
            {"id": 5, "x": 5},
        ]
    again = job(_.x >= 0)  # a restart goes on from the sink: nothing is written again
    assert refresh(again) == ["skipped", "skipped"]
    assert [n._stage.view.resumed.split(" ")[0] for n in again] == ["resumed", "resumed"]
