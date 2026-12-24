"""One job over one source with cursors, its nodes refreshed together, in
parts or one by one, with restarts, failures and dropped states in between:
no row is lost or written twice (#5356, #5368, ruling 530 amendment B)."""

from __future__ import annotations

import collections
import pathlib
import random
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from sverify import nodes as stages
from sverify.io import DeltaSink, from_files, from_frame, from_query

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

DAY = datetime(2026, 11, 3)
SCHEMA = pa.schema([("k", pa.int64()), ("ts", pa.timestamp("us"))])


def tab(ks: Any) -> pa.Table:
    ts = [DAY + timedelta(minutes=30 * k) for k in ks]
    return pa.table({"k": list(ks), "ts": ts}, schema=SCHEMA)


def keep(e: Any) -> Any:
    return e.select("k")


def totals(e: Any) -> Any:
    return e.group_by(par=e.k % 2).aggregate(s=e.k.sum(), n=e.count())


def evens(e: Any) -> Any:
    return e.filter(e.k % 2 == 0).select("k")


@sv.transform(requires={"events": [sv.arrives_within("ts", timedelta(hours=3))]})
def hourly(events: Any) -> Any:
    return events.group_by(events.ts.truncate("h").name("hour")).aggregate(n=events.count())


NODES = {"keep": keep, "totals": totals, "evens": evens, "hourly": hourly}


def truth(node: str, ks: list[int]) -> list[tuple[Any, ...]]:
    if node == "keep":
        return sorted((k,) for k in ks)
    if node == "evens":
        return sorted((k,) for k in ks if k % 2 == 0)
    if node == "hourly":
        return sorted(collections.Counter(DAY + timedelta(hours=k // 2) for k in ks).items())
    return [(par, sum(of), len(of)) for par in (0, 1) if (of := [k for k in ks if k % 2 == par])]


def held(path: pathlib.Path) -> list[tuple[Any, ...]]:
    rows = DeltaTable(str(path)).to_pyarrow_table().to_pylist()
    return sorted(tuple(r.values()) for r in rows)


class Job:
    """Its nodes' names, the rows that arrived, and a fresh process's nodes."""

    def __init__(self, tmp: pathlib.Path, kind: str, names: list[str]) -> None:
        self.tmp, self.kind, self.names, self.ks, self.files = tmp, kind, names, [], 0
        (tmp / "in").mkdir()
        self.nodes: dict[str, Any] = {}

    def add(self, *new: int) -> None:
        self.ks += new
        if self.kind == "files":
            pq.write_table(tab(new), self.tmp / "in" / f"f{self.files:03d}.parquet")
            self.files += 1

    def start(self) -> None:
        if self.kind == "files":
            source = from_files(str(self.tmp / "in"), name="events")
        else:
            source = from_query(
                lambda c: tab([k for k in self.ks if c is None or k > c]),
                cursor_on="k",
                name="events",
            )
        self.nodes = {
            n: source.pipe(NODES[n.split("-")[0]]).write(DeltaSink(str(self.tmp / n)))
            for n in self.names
        }

    def refresh(self, *names: str) -> list[str]:
        out = sv.group(*[self.nodes[n] for n in names or self.names]).refresh()
        return [str(n.started) for n in out.nodes]

    def right(self, *names: str) -> None:
        for n in names or self.names:
            assert held(self.tmp / n) == truth(n.split("-")[0], self.ks), n


KINDS = pytest.mark.parametrize("kind", ["query", "files"])


@KINDS
@pytest.mark.parametrize("steps", [1, 2, 3])
def test_a_node_that_lags_at_a_restart_gets_every_row(
    tmp_path: pathlib.Path, kind: str, steps: int
) -> None:
    """The number its sink recorded is another read's in the new process."""
    job = Job(tmp_path, kind, ["keep-0", "keep-1"])
    job.add(1, 2)
    job.start()
    job.refresh()
    job.add(3)
    job.start()
    job.refresh("keep-1")
    job.add(4)
    job.start()
    job.refresh("keep-0")
    for k in range(5, 4 + steps):
        job.add(k)
        job.refresh("keep-0")
    job.refresh("keep-1")
    job.right()
    job.add(99)
    job.refresh("keep-1")
    job.right("keep-1")


@KINDS
@pytest.mark.parametrize("order", [("keep-0", "keep-1"), ("keep-1", "keep-0")])
@pytest.mark.parametrize("new", [False, True])
def test_two_sinks_at_one_number_with_other_reads(
    tmp_path: pathlib.Path, kind: str, order: tuple[str, str], new: bool
) -> None:
    job = Job(tmp_path, kind, ["keep-0", "keep-1"])
    job.add(1, 2)
    job.start()
    job.refresh()
    job.add(3)
    job.start()
    job.refresh("keep-1")
    job.add(4)
    job.start()
    job.refresh("keep-0")
    if new:
        job.add(5)
    job.start()
    job.refresh(*order)
    job.right()


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_two_sinks_at_one_number_with_other_contents(
    tmp_path: pathlib.Path, order: tuple[int, int]
) -> None:
    """A source without cursors, whose reads a sink tells by their digest."""
    ks = [1, 2]

    def start() -> list[Any]:
        source = from_frame(lambda: tab(ks), name="events")
        return [source.pipe(keep).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in (0, 1)]

    sv.group(*start()).refresh()
    ks.append(3)
    start()[1].refresh()
    ks.append(4)
    start()[0].refresh()
    versions = [DeltaTable(str(tmp_path / f"n{i}")).version() for i in (0, 1)]
    assert versions[0] == versions[1]
    nodes = start()
    sv.group(*[nodes[i] for i in order]).refresh()
    for i in (0, 1):
        assert held(tmp_path / f"n{i}") == truth("keep", ks)


@KINDS
def test_a_restart_without_new_rows_resumes_each_node(tmp_path: pathlib.Path, kind: str) -> None:
    """Refreshed one by one: the second has final buckets, and would stop."""
    job = Job(tmp_path, kind, ["keep", "hourly"])
    job.add(*range(1, 20))
    job.start()
    job.refresh("keep")
    job.refresh("hourly")
    for _ in range(2):
        job.start()
        for n in job.names:
            assert job.refresh(n)[0].startswith("resumed")
    job.right()


@KINDS
def test_an_empty_batch_moves_no_node_apart(tmp_path: pathlib.Path, kind: str) -> None:
    """It moves the cursor and not the version: both nodes record one read."""
    job = Job(tmp_path, kind, ["keep", "hourly"])
    job.add(1, 2)
    job.start()
    job.refresh()
    job.add(3)
    job.refresh("keep")
    job.add()
    job.refresh()
    job.add(4)
    job.start()
    assert all(s.startswith("resumed") for s in job.refresh())
    job.right()


def one_read_two_numbers(tmp: pathlib.Path, kind: str) -> Job:
    """A job whose sinks hold every row at one cursor, `hourly` as v2 and
    `keep` as v3 (#5384)."""
    job = Job(tmp, kind, ["keep", "hourly"])
    job.add(*range(1, 21))
    job.start()
    job.refresh()
    job.add(21, 22)
    job.refresh("keep")  # v2, up to 22
    job.add(23, 24)
    job.start()
    job.refresh("hourly")  # from v1; 21 to 24 are its v2
    job.refresh("keep")  # its v2 is another read, so v3
    return job


@KINDS
@pytest.mark.parametrize("order", [("keep", "hourly"), ("hourly", "keep")])
@pytest.mark.parametrize("new", [False, True])
def test_one_read_under_two_numbers_resumes(
    tmp_path: pathlib.Path, kind: str, order: tuple[str, str], new: bool
) -> None:
    """The node with final buckets has the lower number, and would stop."""
    job = one_read_two_numbers(tmp_path, kind)
    records = [DeltaTable(str(tmp_path / n)).version() for n in order]
    if new:
        job.add(25)
    job.start()
    for n in order:
        assert job.refresh(n)[0].startswith("resumed")
    job.right()
    after = [DeltaTable(str(tmp_path / n)).version() for n in order]
    assert after == [v + new for v in records]  # nothing new, nothing written
    job.add(26 if new else 25)
    for n in reversed(order):
        job.refresh(n)
    job.right()
    job.start()
    assert all(s.startswith("resumed") for s in job.refresh())


@KINDS
@pytest.mark.parametrize("fails", ["hourly", "keep"])
def test_a_node_that_fails_still_resumes_later(
    tmp_path: pathlib.Path, kind: str, fails: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other one goes on alone, and the log keeps what this one needs. If
    `hourly` fails, the source was restored for it and again for `keep`; if
    `keep` does, at the lower number, which its record doesn't have."""
    job, other = one_read_two_numbers(tmp_path, kind), "keep" if fails == "hourly" else "hourly"
    job.start()
    if fails == "keep":
        job.refresh("hourly")
    build = stages._Stage.build

    def down(node: Any, *args: Any, **kw: Any) -> Any:
        if node is job.nodes[fails]:
            raise Down
        return build(node, *args, **kw)

    monkeypatch.setattr(stages._Stage, "build", staticmethod(down))
    job.add(25)
    with pytest.raises(Down):
        job.refresh("hourly", "keep")
    for k in (26, 27, 28):
        job.refresh(other)
        job.add(k)
    monkeypatch.undo()
    assert job.refresh(fails)[0].startswith("resumed")
    job.refresh(other)
    job.right()


@KINDS
def test_a_later_read_at_the_same_cursor_is_computed_again(
    tmp_path: pathlib.Path, kind: str
) -> None:
    """Only the read the source was restored with counts (ruling 534, R2)."""
    job = Job(tmp_path, kind, ["keep", "evens", "totals"])
    job.add(1, 2)
    job.start()
    job.refresh()
    job.add(3)
    job.refresh("evens")
    job.add(4)
    job.refresh("evens")  # v3, at 4
    job.start()
    assert job.refresh("keep")[0].startswith("resumed")  # from v1; 3 and 4 are its v2
    assert job.refresh("evens")[0].startswith("computed")
    job.right("keep", "evens")


class Down(Exception):
    pass


def schedule(seed: int, tmp: pathlib.Path, patch: pytest.MonkeyPatch) -> None:
    """A random run of one job. Its nodes end with every row, and a node isn't
    computed again if its record is of the read the source is restored at: the
    newest among the first nodes refreshed after the restart."""
    r = random.Random(seed)
    kind = r.choice(["query", "files"])
    names = r.sample(list(NODES), r.choice([2, 3, 3, 4]))
    job = Job(tmp, kind, names)
    job.add(1, 2)
    job.start()
    job.refresh()
    at = dict.fromkeys(names, 2)
    fresh: set[str] = set()
    base: int | None = None
    build = stages._Stage.build
    for _ in range(r.randint(6, 16)):
        a = r.random()
        if a < 0.4:
            n = r.choice([0, 1, 1, 2])
            job.add(*range(len(job.ks) + 1, len(job.ks) + 1 + n))
            continue
        if a < 0.6:
            job.start()
            fresh, base = set(names), None
            continue
        every = r.random() < 0.5
        some = names if every else r.sample(names, r.randint(1, len(names)))
        some = [n for n in names if n in some] if r.random() < 0.5 else list(some)
        if fresh and base is None:
            base = max(at[n] for n in some)
        bad = r.choice(some) if r.random() < 0.2 else None

        def down(node: Any, *args: Any, bad: str | None = bad, **kw: Any) -> Any:
            if bad and node is job.nodes[bad]:
                raise Down
            return build(node, *args, **kw)

        patch.setattr(stages._Stage, "build", staticmethod(down))
        started: list[str] = []
        try:
            started, done = job.refresh(*some), some
        except Down:
            assert bad is not None
            done = some[: some.index(bad)]
        except stages.SinkKept:
            assert "hourly" in fresh and at["hourly"] != base
            return
        for n, how in zip(some, started, strict=False):
            if n in fresh and how != "None" and not how.startswith("resumed"):
                assert at[n] != base, f"seed {seed}: {n} {how}"
        for n in done:
            at[n] = len(job.ks)
            fresh.discard(n)
    if current := [n for n in names if at[n] == len(job.ks)]:
        job.right(*current)


@pytest.mark.parametrize("seed", [24, 32, 34, 133, 184, 546])
def test_random_schedules_of_one_job(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    schedule(seed, tmp_path, monkeypatch)
