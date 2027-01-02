"""A restarted node whose stored rows break a guarantee that is new to their record: it is
computed again where its sources still give every row, and stops otherwise (ruling 676, #6763)."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.incremental import Fact, ResumeRefused, Snapshot, SourceBatch, StoredRowsBreak
from sverify.io import DeltaSink, DeltaSource, IcebergSink

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

INT = pa.int64()
Row = tuple[int, int | None]


def table(*rows: Row) -> pa.Table:
    return pa.table({n: pa.array([r[i] for r in rows], INT) for i, n in enumerate(("id", "x"))})


def stored(path: Any) -> list[tuple[Any, ...]]:
    rows = DeltaTable(path).to_pyarrow_table().to_pylist()
    return sorted((tuple(r.values()) for r in rows), key=str)


@sv.transform()
def marked(kept: Any) -> Any:
    return kept.mutate(z=1)


@sv.transform()
def total(marked: Any) -> Any:
    return marked.aggregate(n=marked.count(), named=marked.x.count())


@pytest.mark.parametrize("policy", ["error", "hold"])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_nodes_after_a_stricter_rule_go_on(tmp_path, engine, policy) -> None:
    """The source is corrected, and then the first node gets the rule. The next one's rows of
    before the correction broke what follows from it, and it stopped at every refresh."""
    src = str(tmp_path / "t")

    def job(rule: Any, out: str = "out") -> Any:
        @sv.transform(requires={"t": [rule]}, on_violation=policy)
        def kept(t: Any) -> Any:
            return t.select("id", "x")

        node = DeltaSource(src, name="t").pipe(kept)
        for step in (None, marked, total):
            node = node if step is None else node.pipe(step)
            node = node.write(DeltaSink(tmp_path / out / node.name))
        return node

    write_deltalake(src, table((1, 1), (2, None)))
    job(_.id > 0).refresh(engine=engine)
    write_deltalake(src, table((1, 1), (2, 5)), mode="overwrite")
    r = job(_.x >= 0).refresh(engine=engine)
    assert r.outcome == "ok"
    assert r.nodes[1].started == (
        "computed: its stored rows break _['x'].notnull(), which their record doesn't have"
    )
    job(_.x >= 0, "new").refresh(engine=engine)
    for name in ("kept", "marked", "total"):
        assert stored(tmp_path / "out" / name) == stored(tmp_path / "new" / name)
    # `total` resumed, and its plan is the one of the nullable `x`. A restart reads the new
    # column, computes it again for that, and the one after resumes.
    for again in ("computed: the plan changed", "resumed from"):
        r = job(_.x >= 0).refresh(engine=engine)
        assert [s.write and s.write.mode for s in r.nodes[:2]] == ["skipped", "skipped"]
        assert str(r.nodes[2].started).startswith(again)
    assert stored(tmp_path / "out" / "total") == stored(tmp_path / "new" / "total")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_next_node_over_iceberg_sinks(tmp_path, engine) -> None:
    """The column that the next node reads becomes `required`, which changes its plan: it's
    computed again for that, and once more at the next restart, which reads the new column."""
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    catalog = sql.SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    src = str(tmp_path / "t")

    def job(rule: Any) -> Any:
        kept = sv.transform(requires={"t": [rule]})(lambda t: t.select("id", "x"))
        node = kept(DeltaSource(src, name="t")).write(IcebergSink(catalog, "db.kept"))
        return node.pipe(sv.transform()(lambda kept: kept.mutate(z=1))).write(
            IcebergSink(catalog, "db.marked")
        )

    write_deltalake(src, table((1, 1), (2, None)))
    job(_.id > 0).refresh(engine=engine)
    write_deltalake(src, table((1, 1), (2, 5)), mode="overwrite")
    modes = []
    for _restart in range(4):
        last = job(_.x >= 0).refresh(engine=engine).nodes[1]
        modes.append(last.write and last.write.mode)
        rows = catalog.load_table("db.marked").scan().to_arrow().to_pylist()
        assert sorted(tuple(r.values()) for r in rows) == [(1, 1, 1), (2, 5, 1)]
    assert modes == ["overwrite", "overwrite", "skipped", "skipped"]


class Given:
    """A table that keeps no history. It states facts of its rows, which nobody checks."""

    name = "t"

    def __init__(self, rows: pa.Table, facts: list[Fact], at: int = 0) -> None:
        self.rows, self.facts, self.at = rows, facts, at

    def schema(self) -> pa.Schema:
        return self.rows.schema

    def latest(self) -> int:
        return self.at

    def snapshot(self, version: int | None = None) -> Snapshot:
        return Snapshot(version=self.at, table=self.rows, facts=self.facts)

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        return SourceBatch.from_snapshot(since, self.at, self.rows, why="no feed")


def positive(ensures: Any) -> Any:
    return sv.transform(requires={"t": ensures}, ensures=ensures)(lambda t: t.select("id", "x"))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("now", [[(1, 1), (2, -5)], [(1, 1)], [(1, 1), (2, 5)]])
def test_a_source_that_may_have_lost_the_row(tmp_path, engine, now) -> None:
    """A source without history may have forgotten a stored row that its result lacks. And one
    that gives the same rows, with a fact that doesn't hold of them, breaks the guarantee again."""
    job = lambda source, *ensures: positive(list(ensures))(source).write(DeltaSink(tmp_path / "o"))  # noqa: E731
    was = [(1, 1), (2, -5)]
    job(Given(table(*was), [])).refresh(engine=engine)
    fact, version = Fact("x >= 0", "stated"), DeltaTable(tmp_path / "o").version()
    for _again in range(2):
        with pytest.raises(StoredRowsBreak, match=r"x.*>= 0.*such as .*-5.*out of `ensures`"):
            job(Given(table(*now), [fact]), _.x >= 0).refresh(engine=engine)
        assert stored(tmp_path / "o") == was
        assert DeltaTable(tmp_path / "o").version() == version


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_way_out_where_the_guarantee_follows(tmp_path, engine) -> None:
    """The second node has no `ensures`, so the message can't say to change it (#6763). It also
    reads a table without history, so its rows of before the correction may not be replaced."""
    src = str(tmp_path / "t")
    beside = Given(table((1, 7), (2, 8)).rename_columns(["id", "y"]), [])
    beside.name = "u"

    def job(rule: Any) -> Any:
        kept = sv.transform(requires={"t": [rule]})(lambda t: t.select("id", "x"))
        both = sv.transform()(lambda k, u: k.join(u, "id").select("id", "x", "y"))
        first = kept(DeltaSource(src, name="t")).write(DeltaSink(tmp_path / "kept"))
        return both(first, beside).write(DeltaSink(tmp_path / "o"))

    write_deltalake(src, table((1, 1), (2, None)))
    job(_.id > 0).refresh(engine=engine)
    write_deltalake(src, table((1, 1), (2, 5)), mode="overwrite")
    says = "isn't in the node's `ensures`: it follows from a precondition before it. Go back to"
    for _again in range(2):
        with pytest.raises(StoredRowsBreak, match=says):
            job(_.x >= 0).refresh(engine=engine)
        assert stored(tmp_path / "o") == [(1, 1, 7), (2, None, 8)]


def test_another_refusal_still_stops(tmp_path, monkeypatch) -> None:
    """Only `StoredRowsBreak` leads to a recomputation."""
    from sverify.incremental import IncrementalView

    def refuse(*_a: Any) -> None:
        raise ResumeRefused("another cause")

    job = lambda: positive([])(Given(table((1, 1)), [])).write(DeltaSink(tmp_path / "o"))  # noqa: E731
    job().refresh()
    monkeypatch.setattr(IncrementalView, "_check_resumed", refuse)
    with pytest.raises(ResumeRefused, match="another cause"):
        job().refresh()
