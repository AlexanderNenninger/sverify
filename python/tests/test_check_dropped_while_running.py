"""A restriction on what a source reads holds only while what implied it holds (#5710, ruling
562): a node that joins a Delta table with a CHECK constraint to another table reads the other
in full, so that dropping the constraint while a job runs, or between two jobs, loses no row.
A sink that an earlier release wrote with the restriction is computed again once."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify import incremental, nodes
from sverify.ibis_substrait.relations import SQLModel
from sverify.io import DeltaSink, DeltaSource, Source

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

IDS = pa.schema([pa.field("id", pa.int64(), nullable=False)])
FEED = {"delta.enableChangeDataFeed": "true"}
ENGINES = ["duckdb", "polars"]


@pytest.fixture
def tables(tmp_path: Path) -> tuple[str, str, str]:
    orders, limits, out = (str(tmp_path / n) for n in ("orders", "limits", "out"))
    write_deltalake(orders, pa.table({"id": [1, 3], "amount": [10, 30]}), configuration=FEED)
    DeltaTable.create(limits, IDS, configuration=FEED)
    DeltaTable(limits).alter.add_constraint({"big": "id >= 3"})
    write_deltalake(limits, pa.table({"id": [3]}, schema=IDS), mode="append")
    return orders, limits, out


def _job(orders: str, limits: str, out: str) -> Any:
    @sv.transform()
    def both(orders: Any, limits: Any) -> Any:
        return orders.join(limits, "id").select("id", "amount")

    return both(DeltaSource(orders), DeltaSource(limits)).write(DeltaSink(out))


def _rows(out: str) -> list[tuple[int, ...]]:
    table = DeltaTable(out).to_pyarrow_table().sort_by("id")
    return [tuple(r.values()) for r in table.to_pylist()]


def _drop_and_add(limits: str) -> None:
    DeltaTable(limits).alter.drop_constraint("big")
    write_deltalake(limits, pa.table({"id": [1]}, schema=IDS), mode="append")


@pytest.mark.parametrize("engine", ENGINES)
def test_a_constraint_dropped_while_the_job_runs_loses_no_row(
    tables: tuple[str, str, str], engine: str
) -> None:
    orders, limits, out = tables
    node = _job(orders, limits, out)
    node.refresh(engine=engine)
    assert _rows(out) == [(3, 30)]
    _drop_and_add(limits)
    node.refresh(engine=engine)
    assert _rows(out) == [(1, 10), (3, 30)]
    node.refresh(engine=engine, audit=True)
    assert _rows(out) == [(1, 10), (3, 30)]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_constraint_dropped_between_two_jobs_loses_no_row(
    tables: tuple[str, str, str], engine: str
) -> None:
    orders, limits, out = tables
    _job(orders, limits, out).refresh(engine=engine)
    _drop_and_add(limits)
    _job(orders, limits, out).refresh(engine=engine, audit=True)
    assert _rows(out) == [(1, 10), (3, 30)]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_check_on_the_table_itself_with_a_filter_then_dropped(
    tmp_path: Path, engine: str
) -> None:
    """A CHECK on the source that is filtered: dropped, a row that fails it arrives."""
    src, out = str(tmp_path / "src"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"id": [3, 4]}, schema=IDS), configuration=FEED)
    DeltaTable(src).alter.add_constraint({"big": "id >= 3"})

    @sv.transform()
    def big(t: Any) -> Any:
        return t.filter(t.id >= 3)

    def job() -> Any:
        return DeltaSource(src, name="t").pipe(big).write(DeltaSink(out))

    node = job()
    node.refresh(engine=engine)
    DeltaTable(src).alter.drop_constraint("big")
    write_deltalake(src, pa.table({"id": [1, 5]}, schema=IDS), mode="append")
    node.refresh(engine=engine)
    assert sorted(r[0] for r in _rows(out)) == [3, 4, 5]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_sink_written_with_the_restriction_is_computed_again_once(
    tables: tuple[str, str, str], engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release before the fix: a Delta constraint counted as a fact of every version, and
    its digest held no entry of #5710. Its wrong rows are computed again, once."""
    orders, limits, out = tables
    with monkeypatch.context() as old:
        old.setattr(nodes, "_STABLE_FACTS", ("Delta constraint", "source filter"))
        old.setattr(incremental, "MEANING_CHANGES", incremental.MEANING_CHANGES[:-1])
        old.setattr(incremental, "KNOWABLE", incremental.KNOWABLE[:-1])
        incremental._changes_of.cache_clear()
        running = _job(orders, limits, out)
        running.refresh(engine=engine)
        _drop_and_add(limits)
        running.refresh(engine=engine)
        assert _rows(out) == [(3, 30)]  # id 1 is missing
    incremental._changes_of.cache_clear()
    started = str(_job(orders, limits, out).refresh(engine=engine).nodes[0].started)
    assert "#5710" in started, started
    assert _rows(out) == [(1, 10), (3, 30)]
    assert str(_job(orders, limits, out).refresh(engine=engine).nodes[0].started).startswith(
        "resumed"
    )


def test_only_a_delta_source_under_a_filter_or_join_knows_the_change(
    tables: tuple[str, str, str],
) -> None:
    orders, limits, _ = tables
    delta = [DeltaSource(orders), DeltaSource(limits)]
    base = ibis.table({"id": "int64"}, name="t")
    assert incremental.known_changes(base.filter(base.id > 1), delta) == ("#5710",)
    assert incremental.known_changes(base.select("id"), delta) == ()
    assert incremental.known_changes("SELECT id FROM t WHERE id > 1", delta) == ("#5710",)
    assert incremental.known_changes("SELECT id, NULL::BIGINT AS b FROM t", delta) == ()
    for sql in (
        "SELECT t.id FROM t JOIN u ON t.id = u.id",
        "SELECT id FROM t WHERE id IN (SELECT id FROM u)",
        "SELECT id FROM t UNION SELECT id FROM u",
        "SELECT id, (SELECT max(id) FROM u) AS m FROM t",
        "SELECT (((",  # does not parse
    ):
        assert incremental.known_changes(sql, delta) == ("#5710",), sql
    assert incremental.known_changes("SELECT sum(z) FROM (SELECT 1 AS z FROM t) q", delta) == ()
    assert incremental.known_changes(base.filter(base.id > 1), []) == ()

    # A `sverify.sql` step is read by its text.
    def step(query: str) -> Any:
        relation: Any = base.op()
        return SQLModel(query=query, inputs=(relation,), names=("t",), schema=base.schema())

    assert (
        incremental.known_changes(step("SELECT id, NULL::BIGINT AS b FROM t").to_expr(), delta)
        == ()
    )
    assert incremental.known_changes(step("SELECT id FROM t WHERE id > 1").to_expr(), delta) == (
        "#5710",
    )


class _Events(Source):
    """A source of its own that forgets rows: events are purged without a delete."""

    def __init__(self, rows: dict[int, int]) -> None:
        super().__init__("events", assumes="k only grows")
        self.rows = rows

    def _since(self, k: Any) -> pa.Table:
        ks = [x for x in sorted(self.rows) if k is None or x > k]
        return pa.table({"k": pa.array(ks, pa.int64()), "v": pa.array([self.rows[x] for x in ks])})

    def read(self, since: Any) -> Any:
        from sverify.io import Batch

        new = self._since(since)
        return Batch(table=new, cursor=max(new["k"].to_pylist(), default=since))

    def restore(self, cursor: Any) -> Any:
        table = self._since(None)
        return table.filter(pa.array([k <= cursor for k in table["k"].to_pylist()]))


def test_a_node_over_a_source_that_forgot_rows_stops_and_keeps_its_table(
    tables: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows that the old release stored may be wrong (#5710), and the source that purged some
    can't give them again: the upgrade stops the node, writes nothing and keeps its table. The
    stop is that of ruling 573 for rows a source forgot; the way on is a new sink."""
    orders, _, out = tables
    events = _Events({k: k for k in range(1, 7)})

    def node() -> Any:
        @sv.transform()
        def joined(orders: Any, events: Any) -> Any:
            return orders.join(events, orders.id == events.k).select("id", "amount")

        return DeltaSource(orders, name="orders").pipe(joined, events=events).write(DeltaSink(out))

    with monkeypatch.context() as old:
        old.setattr(nodes, "_STABLE_FACTS", ("Delta constraint", "source filter"))
        old.setattr(incremental, "MEANING_CHANGES", incremental.MEANING_CHANGES[:-1])
        old.setattr(incremental, "KNOWABLE", incremental.KNOWABLE[:-1])
        incremental._changes_of.cache_clear()
        node().refresh()
    incremental._changes_of.cache_clear()
    held, before = DeltaTable(out).to_pyarrow_table(), DeltaTable(out).version()
    events.rows = {k: v for k, v in events.rows.items() if k > 1}  # the source purged k = 1
    with pytest.raises(nodes.SinkKept):
        node().refresh()
    assert DeltaTable(out).version() == before
    assert DeltaTable(out).to_pyarrow_table().equals(held)
