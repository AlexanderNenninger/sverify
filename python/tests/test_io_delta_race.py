"""Two processes refreshing the same `DeltaSink` (#517): A reads what the sink
committed, B commits, then A writes. A's commit must fail, with an error
naming the sink, and A's next refresh must recover. On DuckDB the sink
commits the files DuckDB wrote (`_write_native`); on Polars it MERGEs."""

import dataclasses
import threading

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import ConcurrentWriteError
from sverify.io import DeltaSink, DeltaSource

SCHEMA = pa.schema([("id", pa.int64()), ("amount", pa.int64())])


@sv.transform(requires={"orders": [_.amount >= 0]})
def paid(orders):
    return orders.filter(orders.amount > 0)


def append(src: str, ids: list[int]) -> None:
    write_deltalake(src, pa.table({"id": ids, "amount": [5] * len(ids)}), mode="append")


def ids(uri: str) -> list[int]:
    return sorted(r["id"] for r in DeltaTable(uri).to_pyarrow_table().to_pylist())


@pytest.fixture
def jobs(tmp_path):
    """Two jobs storing `paid` in the same sink, both at orders@v1."""
    src, sink = str(tmp_path / "orders"), str(tmp_path / "paid")
    DeltaTable.create(src, SCHEMA, configuration={"delta.enableChangeDataFeed": "true"})
    append(src, [1, 2])

    def job():
        return paid(DeltaSource(src)).write(DeltaSink(sink))

    return src, sink, job(), job()


def committing(monkeypatch, sink) -> threading.Event:
    """Set from when `sink` starts to commit: a refresh reads the record before
    it computes too, and a race there is another one."""
    original, begun = DeltaSink._commit, threading.Event()

    def commit(self, *args, **kwargs):
        if self is sink:
            begun.set()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DeltaSink, "_commit", commit)
    return begun


def hold(monkeypatch, a, method: str, then) -> None:
    """Run `then` once, when `a`'s sink is past `DeltaSink.<method>` in its
    commit: the hook stands in for the scheduler pausing process A there."""
    original, begun = getattr(DeltaSink, method), committing(monkeypatch, a.sink)

    def held(self, *args):
        out = original(self, *args)
        if self is a.sink and begun.is_set():
            monkeypatch.setattr(DeltaSink, method, original)
            then()
        return out

    monkeypatch.setattr(DeltaSink, method, held)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_second_writer_of_an_epoch_skips(jobs, monkeypatch, engine):
    src, sink, a, b = jobs
    a.refresh(engine=engine)
    b.refresh(engine=engine)
    append(src, [3])
    # The issue's repro: A is held after reading the sink's last transaction.
    hold(monkeypatch, a, "contract", lambda: b.refresh(engine=engine))
    # A lost the commit race to a run that wrote this very state: it reports that.
    assert a.refresh(engine=engine).writes[0].mode == "skipped"
    assert ids(sink) == [1, 2, 3]
    assert DeltaTable(sink).transaction_version("sverify:paid") == 2
    # A recovers: the sink holds this state, and later changes merge on it.
    append(src, [4])
    a.refresh(engine=engine)
    assert ids(sink) == [1, 2, 3, 4]
    b.refresh(engine=engine)
    assert ids(sink) == [1, 2, 3, 4]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_commit_delta_rs_rejects(jobs, monkeypatch, engine):
    """B commits after A's last check: delta-rs's conflict check on A's
    snapshot rejects A's commit (`CommitFailedError`)."""
    src, sink, a, b = jobs
    a.refresh(engine=engine)
    b.refresh(engine=engine)
    append(src, [3])

    def b_commits():
        b.refresh(engine=engine)
        monkeypatch.setattr(DeltaSink, "_check", lambda *args: None)

    hold(monkeypatch, a, "_check", b_commits)
    # A lost the commit race to a run that wrote this very state: it reports that.
    assert a.refresh(engine=engine).writes[0].mode == "skipped"
    monkeypatch.undo()
    assert ids(sink) == [1, 2, 3]
    assert a.refresh(engine=engine).writes[0].mode == "skipped"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_an_older_write_does_not_land_on_a_newer_state(jobs, monkeypatch, engine):
    src, sink, a, b = jobs
    a.refresh(engine=engine)
    b.refresh(engine=engine)
    append(src, [3])

    def b_is_ahead():
        append(src, [4])
        b.refresh(engine=engine)  # epoch 3, A writes epoch 2

    hold(monkeypatch, a, "contract", b_is_ahead)
    with pytest.raises(ConcurrentWriteError):
        a.refresh(engine=engine)
    assert ids(sink) == [1, 2, 3, 4]
    # A catches up to B's state, and writes on from it.
    a.refresh(engine=engine)
    append(src, [5])
    a.refresh(engine=engine)
    assert ids(sink) == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_two_writers_creating_the_table(jobs, monkeypatch, engine):
    _src, sink, a, b = jobs
    hold(monkeypatch, a, "contract", lambda: b.refresh(engine=engine))
    # A lost the commit race to a run that wrote this very state: it reports that.
    assert a.refresh(engine=engine).writes[0].mode == "skipped"
    assert ids(sink) == [1, 2]
    assert a.refresh(engine=engine).writes[0].mode == "skipped"


def delete(src: str, i: int) -> None:
    DeltaTable(src).delete(f"id = {i}")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_change_does_not_land_on_another_writers_commit(jobs, engine):
    """#963: A wrote orders@v1; B commits v2 (row 3 in); the source drops
    row 3 again (v3). A's change since v1 is empty for row 3, so written on
    B's commit it would keep row 3. A replaces the rows instead."""
    src, sink, a, b = jobs
    a.refresh(engine=engine)
    b.refresh(engine=engine)
    append(src, [3])
    b.refresh(engine=engine)
    delete(src, 3)
    a.refresh(engine=engine)
    assert ids(sink) == [1, 2]
    append(src, [4])
    a.refresh(engine=engine)
    assert ids(sink) == [1, 2, 4]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_restart_does_not_write_on_a_late_commit(tmp_path, monkeypatch, engine):
    """#963, the TLA+ model's trace (docs/refresh-findings.md):
    the old process has computed v2 when a new one starts at v3 and resumes
    from the sink's v1; then the old process's commit lands. The new
    process's change since v1 must not be written on it."""
    src, sink = str(tmp_path / "orders"), str(tmp_path / "paid")
    DeltaTable.create(src, SCHEMA, configuration={"delta.enableChangeDataFeed": "true"})
    append(src, [1, 2])

    def job():
        return paid(DeltaSource(src)).write(DeltaSink(sink))

    old = job()
    old.refresh(engine=engine)
    append(src, [3])
    new = job()
    computed, land = threading.Event(), threading.Event()
    contract, stored = DeltaSink.contract, DeltaSink._stored
    begun = committing(monkeypatch, old.sink)

    def held_contract(self, *args):
        if self is old.sink and begun.is_set():
            computed.set()  # the old process is about to write v2
            assert land.wait(60)
        return contract(self, *args)

    def held_stored(self):
        out = stored(self)
        if self is new.sink:
            land.set()  # the new process has read v1: the old commit lands
            writer.join(60)
        return out

    monkeypatch.setattr(DeltaSink, "contract", held_contract)
    monkeypatch.setattr(DeltaSink, "_stored", held_stored)
    errors: list[BaseException] = []

    def run_old():
        try:
            old.refresh(engine=engine)
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)

    writer = threading.Thread(target=run_old)
    writer.start()
    assert computed.wait(60)
    delete(src, 3)
    new.refresh(engine=engine)
    writer.join(60)
    assert not errors
    assert ids(sink) == [1, 2]
    assert DeltaTable(sink).transaction_version("sverify:paid") == 3


@sv.transform(requires={"other": [_.amount >= 0]})
def paid_other(other):
    """Another plan for the same sink, as a deploy brings it."""
    return other.filter(other.amount > 1)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_another_plans_commit_at_the_same_epoch_fails_the_write(
    jobs, tmp_path, monkeypatch, engine
):
    """#964 (the TLA+ model's `today-aba` trace): A read epoch 1; another
    plan replaces the rows at epoch 1 too. The epoch's value is the same, but
    A's change must not land on the other plan's rows."""
    src, sink, a, _b = jobs
    a.refresh(engine=engine)
    other = str(tmp_path / "other")
    DeltaTable.create(other, SCHEMA, configuration={"delta.enableChangeDataFeed": "true"})
    append(other, [7, 8])
    b = paid_other(DeltaSource(other)).write(DeltaSink(sink))
    append(src, [3])
    hold(monkeypatch, a, "contract", lambda: b.refresh(engine=engine))
    with pytest.raises(ConcurrentWriteError):
        a.refresh(engine=engine)
    assert ids(sink) == [7, 8]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_writer_behind_the_record_does_not_write_over_it(jobs, monkeypatch, engine):
    """#1025: A pins orders@v2; before A reads the sink's record, B commits
    orders@v3. A is behind the record of the same table: it skips, and the
    sink keeps B's later state."""
    src, sink, a, b = jobs
    a.refresh(engine=engine)
    b.refresh(engine=engine)
    append(src, [3])
    original, begun = DeltaSink.contract, committing(monkeypatch, a.sink)

    def b_first(self, *args):
        if self is a.sink and begun.is_set():
            monkeypatch.setattr(DeltaSink, "contract", original)
            append(src, [4])
            b.refresh(engine=engine)
        return original(self, *args)

    monkeypatch.setattr(DeltaSink, "contract", b_first)
    w = a.refresh(engine=engine).writes[0]
    assert w.mode == "skipped"
    assert ids(sink) == [1, 2, 3, 4]
    assert DeltaTable(sink).transaction_version("sverify:paid") == 3


@pytest.mark.parametrize("other", [False, True])
def test_a_conflict_skips_only_for_a_state_of_the_same_conditions(jobs, monkeypatch, other):
    """#4319: B commits the state A is about to write, between A's read of the
    record and its commit. A skips, unless the record's rows were kept by
    other conditions: the plan and the versions alone don't tell."""
    src, sink, a, b = jobs
    a.refresh()
    b.refresh()
    append(src, [3])
    original, reads = DeltaSink.contract, []
    begun = committing(monkeypatch, a.sink)

    def contract(self, *args):
        found = original(self, *args)
        if self is not a.sink or not begun.is_set():
            return found
        reads.append(found)
        if len(reads) == 1:
            b.refresh()  # commits what A is about to write
        elif other:
            assert found is not None
            return dataclasses.replace(
                found, conditions={"orders": {'["orders", "id > 0"]': "quarantine"}}
            )
        return found

    monkeypatch.setattr(DeltaSink, "contract", contract)
    if other:
        with pytest.raises(ConcurrentWriteError):
            a.refresh()
    else:
        assert a.refresh().writes[0].mode == "skipped"
    assert len(reads) >= 2 and ids(sink) == [1, 2, 3]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_another_apps_commit_after_the_read_fails_the_write(jobs, monkeypatch, engine):
    """Another application appends to the sink between `contract()` and the
    commit (#3687): the commit is conditional on the version read, so it
    fails rather than land on the foreign row, and the next refresh
    replaces the table."""
    src, sink, a, _b = jobs
    a.refresh(engine=engine)
    append(src, [3])
    hold(monkeypatch, a, "contract", lambda: append(sink, [99]))
    with pytest.raises(ConcurrentWriteError):
        a.refresh(engine=engine)
    assert ids(sink) == [1, 2, 99]
    assert a.refresh(engine=engine).writes[0].mode == "overwrite"
    assert ids(sink) == [1, 2, 3]


def test_a_compaction_after_the_read_fails_a_native_delete(jobs, monkeypatch):
    """Another process compacts the sink between `contract()` and a native
    commit that deletes rows (#3745): the commit is conditional on the read
    version, so the refresh raises `ConcurrentWriteError`, not `KeyError`,
    and the next one merges."""
    src, sink, a, _b = jobs
    a.refresh(engine="duckdb")
    append(src, [3])
    a.refresh(engine="duckdb")
    DeltaTable(src).delete("id = 1")
    hold(monkeypatch, a, "_opened", lambda: DeltaTable(sink).optimize.compact())
    with pytest.raises(ConcurrentWriteError):
        a.refresh(engine="duckdb")
    assert a.refresh(engine="duckdb").writes[0].mode in ("merge", "overwrite")
    assert ids(sink) == [2, 3]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_batch_without_output_rows_commits_its_record(jobs, engine):
    """A batch the node filters out still commits the record (#3756): the
    table holds the state's epoch, so the next quiet refresh skips."""
    src, sink, a, _b = jobs
    a.refresh(engine=engine)
    write_deltalake(src, pa.table({"id": [9], "amount": [0]}, schema=SCHEMA), mode="append")
    a.refresh(engine=engine)
    assert DeltaTable(sink).transaction_version("sverify:paid") == 2
    assert a.refresh(engine=engine).writes[0].mode == "skipped"
    assert ids(sink) == [1, 2]
