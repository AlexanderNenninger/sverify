"""Every small case of a job that stops at one of its writes, beside a job that never stopped.

A case is a few rows that share a key, and what the source adds to them and deletes: before
the stop, in the batch that stops, while the job is down, and after. No two cases share a key,
so one job has them all, and a stop hits every one at once."""

from __future__ import annotations

import itertools
import os
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify import _quarantine

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import (  # noqa: E402
    Batch,
    DeltaSink,
    DeltaSource,
    Source,
    from_files,
    from_frame,
    from_query,
)

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
MOST = int(os.environ.get("SVERIFY_STOPS_MOST", "1"))
"""At most this many rows a case adds or deletes in the batch that stops, and as many while
the job is down. 2 is slower, and was run by hand."""

SCHEMA = pa.schema([("n", pa.int64()), ("id", pa.int64()), ("v", pa.int64())])
Row = tuple[int, int, int]
KINDS = [
    "log",
    # The others count deletes as the source's own table does, and take twice as long.
    *(pytest.param(k, marks=pytest.mark.slow) for k in ("delta", "frame", "files", "query")),
]
KEYS = {
    # The (id, v) of each row of a case: the second has the id of the first.
    "one key": [(0, 1), (0, 2), (0, -1)],  # the last breaks `v > 0`
    "two keys": [(0, 1), (0, 2), (1, 1)],  # the last has the v of the first
}
ENDS = {
    # Each sink's stop, what goes on after it, and where that stops in turn, if it does.
    "a": ("before the quarantine", "a new job", None),
    "b": ("between", "the same job", None),
    "c": ("between", "a new job", None),
    "d": ("between", "a new job", "between"),
    "e": ("between", "a new job", "after the sink"),
    "f": ("between", "the same job", "between"),
    "g": ("between", "the same job", "after the sink"),
    "h": ("after the sink", "the same job", None),
    "i": ("after the sink", "a new job", None),
    "j": ("after the sink", "the same job", "between"),
    "k": ("after the sink", "a new job", "between"),
    "l": ("after the sink", "the same job", "after the sink"),
    "m": ("after both", "a new job", None),
}


class Step(NamedTuple):
    """The rows that a case adds and deletes between two reads, by their place in `KEYS`."""

    adds: tuple[int, ...] = ()
    deletes: tuple[int, ...] = ()


def _steps(most: int, deletes: bool) -> list[Step]:
    ops = [(up, i) for up in ((True, False) if deletes else (True,)) for i in range(3)]
    words = (w for n in range(most + 1) for w in itertools.combinations_with_replacement(ops, n))
    return [Step(tuple(i for up, i in w if up), tuple(i for up, i in w if not up)) for w in words]


def cases(deletes: bool) -> Iterator[tuple[Step, Step, Step, Step]]:
    """What the source has first, and its changes in the lost batch, while the job is down
    and after the restart, without a delete of a row it doesn't have."""
    later = [Step(), Step((1,)), *([Step((), (0,))] if deletes else [])]
    changes = _steps(MOST, deletes), _steps(MOST, deletes), later
    for case in itertools.product(_steps(2, False), *changes):
        have: Counter[int] = Counter()
        for step in case:
            have.update(step.adds)
            have.subtract(step.deletes)
            if min(have.values(), default=0) < 0:
                break
        else:
            yield case


def table(rows: Iterable[Row]) -> pa.Table:
    return pa.Table.from_pylist([dict(zip(SCHEMA.names, r, strict=True)) for r in rows], SCHEMA)


class Log(Source):
    """`t` from a log of batches with their deletes. It may forget rows, so its records say
    nothing of those set aside."""

    def __init__(self, log: list[tuple[list[Row], list[Row]]], purged: int = 0) -> None:
        super().__init__("t", schema=SCHEMA, assumes="the log keeps its deletes")
        self.log, self.purged = log, purged

    def read(self, since: Any) -> Batch | None:
        if not (new := self.log[since or 0 :]):
            return None
        added, deleted = (Counter(r for step in new for r in step[i]) for i in (0, 1))
        # A batch may only delete rows that the source held at `since`.
        within = deleted - self.held(since or 0)
        return Batch(
            kind="changes",
            table=table((added - within).elements()),
            deletes=table((deleted - within).elements()),
            cursor=len(self.log),
        )

    def held(self, cursor: int) -> Counter[Row]:
        rows: Counter[Row] = Counter()
        for added, deleted in self.log[:cursor]:
            rows.update(added)
            rows.subtract(deleted)
        return rows

    def restore(self, cursor: Any) -> pa.Table:
        """The rows at `cursor`, without as many copies of each as were purged since."""
        return table(r for r, n in self.held(cursor).items() for _i in range(n - self.purged))


class World:
    """One source with every case's rows, and the jobs that read it."""

    def __init__(self, root: Path, kind: str, keys: str) -> None:
        self.root, self.kind, self.keys = root, kind, keys
        self.log: list[tuple[list[Row], list[Row]]] = []
        self.rows: Counter[Row] = Counter()
        (root / "in").mkdir(parents=True)

    def row(self, case: int, i: int) -> Row:
        id_, v = KEYS[self.keys][i]
        at = len(self.log) + 1 if self.kind == "query" else 1  # a query's cursor
        return at, 10 * case + id_, -1 if v < 0 else 10 * case + v

    def change(self, steps: Iterable[Step]) -> None:
        every = list(enumerate(steps))
        added = [self.row(c, i) for c, step in every for i in step.adds]
        deleted = [self.row(c, i) for c, step in every for i in step.deletes]
        self.log.append((added, deleted))
        self.rows.update(added)
        self.rows.subtract(deleted)
        if self.kind == "files" and added:
            pq.write_table(table(added), self.root / "in" / f"{len(self.log)}.parquet")
        if self.kind == "delta":
            uri = str(self.root / "in" / "t")
            if added or len(self.log) == 1:
                write_deltalake(
                    uri,
                    table(added),
                    mode="append",
                    configuration={"delta.enableChangeDataFeed": "true"},
                )
            if deleted:  # a delete takes every copy of a row, so those that stay come back
                ids = {r[1] for r in deleted}
                DeltaTable(uri).delete(f"id IN ({', '.join(map(str, ids))})")
                left = [r for r in self.rows.elements() if r[1] in ids]
                write_deltalake(uri, table(left), mode="append")

    def source(self) -> Any:
        match self.kind:
            case "files":
                return from_files(str(self.root / "in"), name="t", schema=SCHEMA)
            case "query":
                return from_query(
                    lambda since: table(
                        r for step in self.log for r in step[0] if since is None or r[0] > since
                    ),
                    cursor_on="n",
                    name="t",
                    schema=SCHEMA,
                )
            case "frame":
                return from_frame(lambda: table(self.rows.elements()), name="t", schema=SCHEMA)
            case "delta":
                return DeltaSource(str(self.root / "in" / "t"), name="t")
        return Log(self.log)

    def job(self, out: str) -> Any:
        """The node, as a process that starts makes it."""
        unique = [sv.unique("id"), *([sv.unique("v")] if self.keys == "two keys" else [])]

        @sv.transform(requires={"t": [_.v > 0, *unique]}, on_violation="quarantine")
        def good(t: Any) -> Any:
            return t

        return good(self.source()).write(DeltaSink(str(self.root / out)))

    def held(self, out: str) -> tuple[Counter[Row], Counter[Row]]:
        """The rows in the sink, and the copies set aside."""
        stored = DeltaTable(str(self.root / out)).to_pyarrow_table().to_pylist()
        aside: Counter[Row] = Counter()
        for r in DeltaTable(str(self.root / f"{out}_quarantine")).to_pyarrow_table().to_pylist():
            n, id_, v = _quarantine.decode_row(r["row"]).values()
            aside[n, id_, v] += r["copies"]
        return Counter((r["n"], r["id"], r["v"]) for r in stored), aside

    def why(self, out: str) -> dict[Row, tuple[list[str], str]]:
        """The conditions and the reason of each row set aside."""
        rows = DeltaTable(str(self.root / f"{out}_quarantine")).to_pyarrow_table().to_pylist()
        return {
            tuple(_quarantine.decode_row(r["row"]).values()): (sorted(r["conditions"]), r["reason"])
            for r in rows
        }


def stopped(monkeypatch: pytest.MonkeyPatch, job: Any, stop: str, engine: str) -> None:
    """Refresh `job`, which stops at one of its writes, where it makes that one."""
    writes: list[str] = []

    def patched(name: str) -> Any:
        write = getattr(DeltaSink, name)

        def once(self: Any, *args: Any) -> Any:
            sink = name == "_write"
            if stop == ("between" if sink else "before the quarantine"):
                raise OSError("stopped")
            done = write(self, *args)
            writes.append(name)
            if stop == "after the sink" and sink:
                raise OSError("stopped")
            if stop == "after both" and not sink and "_write" in writes:
                raise OSError("stopped")
            return done

        return once

    with monkeypatch.context() as m:
        for name in ("_write", "_write_quarantine"):
            m.setattr(DeltaSink, name, patched(name))
        try:
            job.refresh(engine=engine)
        except OSError as e:
            assert str(e) == "stopped"  # noqa: PT017 - a job without that write goes on


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("keys", KEYS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_job_that_stops_ends_like_one_that_never_did(
    tmp_path, monkeypatch, kind, keys, engine
) -> None:
    """Each stop is a sink of its own over the same source. After it the same job goes on, or a
    new one, and either may stop once more, there or at another write (#6699)."""
    every = list(cases(deletes=kind in ("log", "delta", "frame")))
    world = World(tmp_path, kind, keys)
    first, lost, down, later = zip(*every, strict=True)
    # Where the source never returns a row of the lost batch, as it deleted it since, one that
    # may forget rows leaves the job to keep it aside, with what clashes with it.
    unsaid = {c for c, s in enumerate(every) if kind == "log" and {*s[1].adds} & {*s[2].deletes}}
    world.change(first)
    jobs = {out: world.job(out) for out in ["never", *ENDS]}
    for job in jobs.values():
        job.refresh(engine=engine)

    def compare(when: str) -> None:
        want = world.held("never")
        rows = +world.rows
        assert want[0] + want[1] == rows, when  # the job that never stopped has every row
        for out, how in ENDS.items():
            got = world.held(out)
            wrong = {r[1] // 10 for a, b in zip(want, got, strict=True) for r in (a - b) + (b - a)}
            if how[:2] == ("between", "a new job"):
                lacks = {r[1] // 10 for r in rows - (got[0] + got[1])}
                wrong -= unsaid - lacks
            if not wrong:  # each row set aside says why, as for the job that never stopped
                a, b = world.why("never"), world.why(out)
                wrong = {r[1] // 10 for r in a.keys() & b.keys() if a[r] != b[r]} - unsaid
                said = [(a[r], b[r]) for r in a.keys() & b.keys() if a[r] != b[r]][:3]
                assert not wrong, f"{when}, {how}: {len(wrong)} reasons differ, such as {said}"
            shown = [(c, *map(tuple, every[c])) for c in sorted(wrong)[:3]]
            assert not wrong, f"{when}, {how}: {len(wrong)} of {len(every)} cases, such as {shown}"

    world.change(lost)
    jobs["never"].refresh(engine=engine)
    for out, (stop, how, _again) in ENDS.items():
        stopped(monkeypatch, jobs[out], stop, engine)
        if how != "the same job":
            jobs[out] = world.job(out)
    world.change(down)
    jobs["never"].refresh(engine=engine)
    for out, (_stop, _how, again) in ENDS.items():
        if again is not None:
            stopped(monkeypatch, jobs[out], again, engine)
            jobs[out] = world.job(out)
        jobs[out].refresh(engine=engine)
    compare("after the restart")
    world.change(later)
    for out in jobs:
        jobs[out] = jobs[out] if out == "never" else world.job(out)
        jobs[out].refresh(engine=engine)
    compare("after the next batch")
    if kind in ("log", "delta", "frame"):
        world.change([Step((), tuple(_left(case))) for case in every])
        for job in jobs.values():
            job.refresh(engine=engine)
        compare("once the source has no row")


def _left(case: Iterable[Step]) -> Iterator[int]:
    """The rows of a case that the source still has."""
    have: Counter[int] = Counter()
    for step in case:
        have.update(step.adds)
        have.subtract(step.deletes)
    return have.elements()


ROW, OTHER = (1, 1, 1), (1, 2, 2)
AFTER, BETWEEN = "after the sink", "between"


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    "steps",
    [
        # What a refresh reads, where it stops, and the copies purged while the job is down.
        [(([ROW], [ROW]), BETWEEN, 1)],
        [(([OTHER], []), BETWEEN, 1)],
        [(([], [ROW]), BETWEEN, 1)],
        [(([], [ROW]), AFTER, 1)],
        [(([], [ROW]), BETWEEN, 1), (([OTHER], []), AFTER, 1)],
        [(([], [ROW]), AFTER, 0), (([ROW], []), BETWEEN, 1)],
    ],
)
def test_a_copy_purged_around_a_stop_stays_aside(tmp_path, monkeypatch, steps, engine) -> None:
    """The source has three copies of a row, of which the sink has one. A copy that it
    deletes leaves the quarantine, and one that it forgets stays."""
    log: list[tuple[list[Row], list[Row]]] = [([ROW] * 3, [])]
    purged = 0

    def job() -> Any:
        @sv.transform(requires={"t": [sv.unique("id")]}, on_violation="quarantine")
        def good(t: Any) -> Any:
            return t

        return good(Log(log, purged)).write(DeltaSink(str(tmp_path / "o")))

    going = job()
    going.refresh(engine=engine)
    for step, stop, gone in steps:
        log.append(step)
        stopped(monkeypatch, going, stop, engine)
        purged += gone
        going = job()
    going.refresh(engine=engine)
    world = World(tmp_path / "w", "log", "one key")
    world.root = tmp_path
    have = Counter(r for step in log for r in step[0]) - Counter(r for step in log for r in step[1])
    assert world.held("o") == (Counter(have.keys()), have - Counter(have.keys()))
