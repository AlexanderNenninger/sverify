"""`Sink._commit`'s decision, case by case, against `Refresh.next` in
`analysis/Sverify/Analysis/Refresh.lean` (#933).

`Refresh.no_corruption` and `Refresh.record_describes_table` are proved of a
transition system whose writers decide with `Refresh.next`; they say something
about sverify only while `Sink._commit` decides the same way. Each row below is
one of `next`'s cases: the sink's record (none, another plan's, this writer's
own, another state of the same plan, ahead of it), whether another
application's commit followed it (`kept`), and the writer's pending write.
The test sets the record and the flag on a sink and checks what `_commit`
does: skip, replace the rows, or write the change (merge). A change to
`next` or to `_commit` that makes them differ fails here.

A source with a cursor (`from_files`, `from_query`) numbers its own reads, so
it runs `RefreshSnap.next` (`RefreshSnapshot.lean`) with the cursor as the
digest (#4315, ruling 526): the last tests have its cases.
"""

from dataclasses import replace

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from sverify.errors import ConcurrentWriteError
from sverify.io import Batch, DeltaSource, Sink, Source

SCHEMA = pa.schema([("id", pa.int64()), ("amount", pa.int64())])
CDF = {"delta.enableChangeDataFeed": "true"}


@sv.transform()
def paid(orders):
    return orders.filter(orders.amount > 0)


class Scripted(Sink):
    """A sink whose record (`contract()`) and foreign-rows flag (`_foreign`)
    the test sets, and which notes how each write was made."""

    def __init__(self):
        super().__init__("out")
        self.record = None
        self.foreign = False
        self.modes: list[str] = []
        self.raise_once = False

    def contract(self, version=None):
        return self.record

    def _foreign(self):
        return self.foreign

    def write(self, change):
        self.modes.append("replace" if change.replace else "merge")
        if self.raise_once:
            # The commit landed, and the acknowledgement was lost.
            self.raise_once = False
            self.record = change.contract
            raise OSError("connection reset after the commit")
        return None


@sv.transform()
def ids(paid):
    return paid.select("id")


def append(uri: str, ids: list[int]) -> None:
    write_deltalake(
        uri, pa.table({"id": ids, "amount": [5] * len(ids)}, schema=SCHEMA), mode="append"
    )


def setup(tmp_path):
    """A node over orders@v1, written once (its own record `c1`), then
    orders@v2: the writer's next state is v2."""
    src = str(tmp_path / "orders")
    DeltaTable.create(src, SCHEMA, configuration=CDF)
    append(src, [1, 2])
    sink = Scripted()
    node = paid(DeltaSource(src)).write(sink)
    node.refresh()
    c1 = sink._last
    assert c1 is not None and c1.sources == {"orders": 1}
    append(src, [3])
    return src, node, sink, c1


def decide(node, sink) -> str:
    written = list(sink.modes)
    try:
        w = node.refresh().writes[0]
    except ConcurrentWriteError:
        assert sink.modes == written
        return "refuse"
    return "skip" if w.mode == "skipped" else sink.modes[-1]


def at(c, v: int):
    """The record `c` at version `v` of orders."""
    return replace(c, sources={"orders": v}, epoch=v)


# (case, the record, kept, what `Refresh.next` decides)
CASES = [
    ("another plan's record", lambda c1: replace(c1, plan="0" * 64), True, "replace"),
    ("rows another application changed", lambda c1: c1, False, "replace"),
    ("the record is this state", lambda c1: at(c1, 2), True, "skip"),
    ("the record is the writer's own", lambda c1: c1, True, "merge"),
    ("the record is another, older state", lambda c1: at(c1, 0), True, "replace"),
    ("the record is ahead of the writer", lambda c1: at(c1, 3), True, "skip"),
    ("the record is ahead, rows changed since", lambda c1: at(c1, 3), False, "refuse"),
]


@pytest.mark.parametrize(
    ("case", "record", "kept", "want"), CASES, ids=lambda x: x if isinstance(x, str) else ""
)
def test_commit_decides_as_next(tmp_path, case, record, kept, want):
    _, node, sink, c1 = setup(tmp_path)
    sink.record, sink.foreign = record(c1), not kept
    assert decide(node, sink) == want, case


@sv.transform()
def both(a, b):
    return a.union(b)


# (the record's versions of a and b, kept, what `Refresh.Sources.order` decides
# for a writer at 2 and 2)
TWO_SOURCES = [
    ((1, 1), True, "write"),
    ((1, 2), True, "write"),
    ((2, 2), True, "skip"),
    ((3, 1), True, "refuse"),
    ((3, 3), True, "skip"),
    ((1, 1), False, "write"),
    ((2, 2), False, "write"),
    ((3, 1), False, "refuse"),
    ((3, 3), False, "refuse"),
]


@pytest.mark.parametrize(("record", "kept", "want"), TWO_SOURCES)
def test_commit_decides_as_order_over_two_sources(tmp_path, record, kept, want):
    """`Refresh.Sources.order` (#5867, ruling 567)."""
    paths = [str(tmp_path / t) for t in "ab"]
    for path in paths:
        DeltaTable.create(path, SCHEMA, configuration=CDF)
        append(path, [1])
    sink = Scripted()
    node = both(*(DeltaSource(p, name=t) for p, t in zip(paths, "ab", strict=True))).write(sink)
    node.refresh()
    first = sink._last
    assert first is not None and first.sources == {"a": 1, "b": 1}
    for path in paths:
        append(path, [2])
    a, b = record
    sink.record = replace(first, sources={"a": a, "b": b}, epoch=a + b)
    sink.foreign = not kept
    got = decide(node, sink)
    assert ("write" if got in ("merge", "replace") else got) == want


def test_no_record():
    """`next none _ _ = write replace`: the first write replaces."""
    sink = Scripted()
    src = sv.io.StaticSource(pa.table({"id": [1], "amount": [5]}), name="orders")
    paid(src).write(sink).refresh()
    assert sink.modes == ["replace"]


def test_a_lost_acknowledgement(tmp_path):
    """`next`'s pending write: the record is the write that raised, so the
    writer skips to it, then writes its next change on it."""
    src, node, sink, c1 = setup(tmp_path)
    sink.record, sink.raise_once = c1, True
    with pytest.raises(OSError):
        node.refresh()
    assert sink.record.sources == {"orders": 2}
    assert decide(node, sink) == "skip"
    append(src, [4])
    assert decide(node, sink) == "merge"


def test_a_record_of_other_versions_with_the_same_sum_is_not_skipped_to():
    """#4321 (I13, J14, K9): a record at `a@2, b@1` is not the state at
    `a@1, b@2`, nor ahead of it, though their versions add up alike. The rows
    of `a` are the same in both, so the writer isn't behind it (ruling 567)."""

    def table(ids):
        return pa.table({"id": ids, "amount": [5] * len(ids)}, schema=SCHEMA)

    sink = Scripted()
    a = sv.io.StaticSource(table([1]), name="a", version=1)
    b = sv.io.StaticSource(table([2]), name="b", version=2)
    node = both(a, b).write(sink)
    node.refresh()
    first = sink._last
    assert first is not None
    sink.record = replace(first, sources={"a": 2, "b": 1})
    assert decide(node, sink) == "replace"
    sink.record = replace(first, sources={"a": 2, "b": 2}, epoch=4)
    assert decide(node, sink) == "skip"


def test_a_writer_behind_the_record_gives_no_rows_downstream(tmp_path):
    """A record ahead of the writer: it skips, and the sink holds another
    writer's rows, which a sink without a reader cannot give. The writer's own
    rows are older ones, so a node reading this one raises instead of reading
    them; once the writer reaches that state, it reads them (#4322)."""
    src, node, sink, c1 = setup(tmp_path)
    after = ids(node)
    after.refresh()
    sink.record = at(c1, 3)
    with pytest.raises(RuntimeError, match="another writer is ahead of this process"):
        after.refresh()
    append(src, [4])
    sink.record = at(c1, 3)
    after.refresh()
    assert sorted(after.to_arrow().column("id").to_pylist()) == [1, 2, 3, 4]


def test_a_lost_acknowledgement_of_the_first_write(tmp_path):
    """The first write lands and its acknowledgement is lost: the writer keeps
    the change since that state, skips to it, and then writes its next change
    on it rather than replacing the rows (#4322)."""
    src = str(tmp_path / "orders")
    DeltaTable.create(src, SCHEMA, configuration=CDF)
    append(src, [1, 2])
    sink = Scripted()
    sink.raise_once = True
    node = paid(DeltaSource(src)).write(sink)
    with pytest.raises(OSError):
        node.refresh()
    assert sink.modes == ["replace"]
    append(src, [3])
    assert decide(node, sink) == "merge"


class Shelf(Source):
    """The ids it has been given so far; its cursor is their number."""

    def __init__(self, ids):
        super().__init__("orders", schema=SCHEMA)
        self.ids = list(ids)

    def rows(self, ids):
        return pa.table({"id": ids, "amount": [5] * len(ids)}, schema=SCHEMA)

    def read(self, since):
        new = self.ids[since or 0 :]
        return Batch(table=self.rows(new), cursor=len(self.ids)) if new else None

    def restore(self, cursor):
        return self.rows(self.ids[:cursor])


# (case, the record's version and cursor, kept, `RefreshSnap.next`'s decision,
# the version it takes). The writer wrote v1 at cursor 1, and has read v2 at 2.
CURSORS = [
    ("the same state (sameOf)", 2, 2, True, "skip", 2),
    ("the same state at a higher number", 7, 2, True, "skip", 7),
    ("the same state at a lower number", 1, 2, True, "skip", 2),
    ("the same state, rows changed since", 2, 2, False, "replace", 2),
    ("the writer's own record", 1, 1, True, "merge", 2),
    ("the writer's own record, rows changed since", 1, 1, False, "replace", 2),
]


@pytest.mark.parametrize(
    ("case", "version", "cursor", "kept", "want", "takes"),
    CURSORS,
    ids=lambda x: x if isinstance(x, str) else "",
)
def test_a_cursor_decides_as_the_digest(case, version, cursor, kept, want, takes):
    source, sink = Shelf([1]), Scripted()
    node = paid(source).write(sink)
    node.refresh()
    c1 = sink._last
    assert c1 is not None and (c1.sources, c1.cursors) == ({"orders": 1}, {"orders": 1})
    source.ids.append(2)
    sink.record, sink.foreign = replace(at(c1, version), cursors={"orders": cursor}), not kept
    assert decide(node, sink) == want, case
    assert source._state is not None and source._state.version == takes


@pytest.mark.parametrize("version", [1, 2, 7])
def test_a_clashing_cursor_takes_a_restart_in_place_of_the_write(version):
    """The record is of another read. `next` would write, above it where it
    clashes (`clashOf`, at 2 and 7) and over it where its version is lower (1).
    `_commit` writes nothing, and the second try starts over at the record's
    cursor, as a process that goes down and comes up does. That is the one
    decision that differs, and a running process of the model may crash at any
    point."""
    source, sink = Shelf([1]), Scripted()
    node = paid(source).write(sink)
    node.refresh()
    c1 = sink._last
    assert c1 is not None
    source.ids += [2, 3]
    clash = replace(at(c1, version), cursors={"orders": 2})
    commit = sink._commit

    def raced():
        sink.record = clash
        return commit()

    sink._commit = raced  # type: ignore[method-assign]
    written = len(sink.modes)
    entry = node.refresh().nodes[0]
    assert len(sink.modes) == written + 1  # the first try wrote nothing
    assert "started over" in str(entry.started)
    assert sink.modes[-1] == "replace"  # the sink can't be read back
    assert sink._last is not None and sink._last.cursors == {"orders": 3}
    assert sink._last.sources["orders"] > version
