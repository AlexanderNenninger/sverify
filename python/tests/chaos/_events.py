"""Events in any order, for the explorer: what can happen to a stored table
between two refreshes, and what must hold after each.

A `Timeline` is one source of samples (a growing `k`, a host, a time, a
value), three nodes over it, each stored in a table of its own, and up to two
jobs that refresh them. `play` runs a list of events:

- the source: rows arrive, the last row is taken back, old rows expire, a row
  breaks a precondition or is corrected, a column is added, the table is
  created again, its old files are vacuumed;
- a job: it refreshes all nodes or one, with at most one fault (a call that
  fails before or after it takes effect, or the other job refreshing just
  before a call), restarts, or compacts and vacuums its tables;
- another writer deletes a row of a stored table.

After every refresh, each table it was asked for is right, with the types it
should have, and so is the table of the rows that `kept` sets aside; if the
refresh raised, each is right or as it was. Right is what the rows give in plain
Python (`result`), not in sverify. That is a fresh build, except where
the source no longer has a row that a table was built from: a query source
that drops old rows, or final time buckets (`sv.arrives_within`) in a
`DeltaSink`, which keeps them. There the table keeps what it had.

`_columns` has another world, an Iceberg table whose columns change.
"""

from __future__ import annotations

import json
import shutil
import warnings
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import CommitFailedError
from deltalake.schema import Field, PrimitiveType
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _columns import Alter, Append, ColumnSetting, Run
from _faults import COMMON, DELTA_SINK, Faults, Interrupt, caused_by_crash
from _ledger import Violation, bag_outcome
from sverify.errors import ConcurrentWriteError, PreconditionError, UnsupportedError
from sverify.io import (
    DeltaSink,
    DeltaSource,
    IcebergSink,
    IcebergSource,
    Sink,
    from_query,
    sink_from,
)
from sverify.nodes import SinkKept

SourceKind = Literal["query", "delta", "iceberg"]
SinkKind = Literal["delta", "iceberg", "callback", "own"]

T0 = datetime(2026, 11, 3)
SAMPLES = pa.schema(
    [
        pa.field("k", pa.int64(), nullable=False),
        pa.field("host", pa.string()),
        pa.field("ts", pa.timestamp("us")),
        pa.field("cpu", pa.int64()),
        pa.field("load", pa.float64()),
    ]
)
CDF = {"delta.enableChangeDataFeed": "true"}
LATENESS = timedelta(hours=1)
#: What sverify says as it records a table without rows of final buckets (ruling 621).
DELETED = "another writer deleted"
VALID = [_.cpu.notnull(), _.cpu >= 0, _.cpu < 1000]


@sv.transform(requires={"samples": VALID}, on_violation="quarantine")
def kept(samples: Any) -> Any:
    return samples.select("k", "host", "cpu")


@sv.transform(requires={"samples": [*VALID, _.load.between(-1e3, 1e3), sv.max_rows(5000)]})
def totals(samples: Any) -> Any:
    return samples.group_by("host").aggregate(
        n=samples.count(),
        cpu=samples.cpu.sum(),
        load=samples.load.sum(),  # another order of the rows can round it differently
        low=samples.load.min(),
        top=samples.load.max(),
    )


@sv.transform(
    requires={
        "samples": [
            sv.arrives_within("ts", LATENESS),
            _.ts >= datetime(2000, 1, 1),
            _.ts < datetime(2100, 1, 1),
            *VALID,
        ]
    }
)
def hourly(samples: Any) -> Any:
    return samples.group_by(bucket=samples.ts.truncate("h")).aggregate(
        n=samples.count(), cpu=samples.cpu.sum()
    )


NODES = {"kept": kept, "totals": totals, "hourly": hourly}
#: The types of each stored table's columns.
TYPES = {
    "kept": ["int64", "string", "int64"],
    "totals": ["string", "int64", "int64", "double", "double", "double"],
    "hourly": ["timestamp[us]", "int64", "int64"],
}


@dataclass(frozen=True)
class Sample:
    """One row of the source: two a hour, the hosts in turn."""

    k: int
    cpu: int

    @property
    def host(self) -> str:
        return "ab"[self.k % 2]

    @property
    def ts(self) -> datetime:
        return T0 + timedelta(minutes=30 * self.k)

    @property
    def load(self) -> float:
        return self.cpu / 10

    @property
    def hour(self) -> datetime:
        return self.ts.replace(minute=0)


def table(samples: Any) -> pa.Table:
    return pa.Table.from_pylist(
        [{c: getattr(s, c) for c in SAMPLES.names} for s in samples], schema=SAMPLES
    )


def result(node: str, samples: Any) -> Counter:
    """What `node` gives over `samples`."""
    if node == "kept":
        return Counter((s.k, s.host, s.cpu) for s in samples if s.cpu >= 0)
    groups: dict[Any, list[Sample]] = defaultdict(list)
    for s in samples:
        groups[s.host if node == "totals" else s.hour].append(s)
    rows = []
    for g, of in groups.items():
        load = [s.load for s in of] if node == "totals" else []
        doubles = (round(sum(load), 6), min(load), max(load)) if load else ()
        rows.append((g, len(of), sum(s.cpu for s in of), *doubles))
    return Counter(rows)


#: What the callback sinks stored, by table: outside the job, as a file is.
SAVED: dict[str, pa.Table] = {}


def save(where: str, rows: pa.Table) -> None:
    """A callback sink's function: a fault point (`callback.save`)."""
    SAVED[where] = rows


#: The tables and records of the sinks of one's own, by table.
HELD: dict[str, tuple[Counter, Any]] = {}


class OwnSink(Sink):
    """Nothing can read it back (it has no `source()`), so a new job can't go on
    from its rows."""

    def __init__(self, where: str, name: str):
        super().__init__(name)
        self.where = where

    def contract(self, version: int | None = None) -> Any:
        return HELD.get(self.where, (None, None))[1]

    def write(self, change: Any) -> None:
        """A fault point (`own.write`)."""
        rows = Counter() if change.replace else HELD[self.where][0].copy()
        rows.update(tuple(r.values()) for r in change.inserts.to_pylist())
        rows.subtract(tuple(r.values()) for r in change.deletes.to_pylist())
        if min(rows.values(), default=0) < 0:
            raise Violation("wrong-result", "a change deletes stored rows only", f"{-rows}")
        HELD[self.where] = +rows, change.contract


class KeepingSink(OwnSink):
    """Keeps final buckets, as `DeltaSink` does. Only `hourly` has one: with sums of
    doubles, such a sink can get a row twice, and sverify warns of it (#5222)."""

    keeps_retired = True


@dataclass
class Timeline:
    root: Path
    source_kind: SourceKind = "delta"
    sink_kind: SinkKind = "delta"
    engine: str = "duckdb"
    rows: list[Sample] = field(default_factory=list)
    """The source's rows now."""
    next_k: int = 0
    tables: int = 0
    """How often the source was created."""
    columns: int = 0
    expired: list[Sample] = field(default_factory=list)
    """The rows that the source dropped once they were final."""
    built_from: dict[str, dict[int, Sample]] = field(default_factory=dict)
    """The rows each stored table reflects, by `k`."""
    final: bool = False
    """Whether a bucket of `hourly`'s table is final. It stays so when the source
    takes back the row that made it final."""
    seen: dict[str, Counter | None] = field(default_factory=dict)
    """The rows of each stored table when it was last read: after each event that
    may change it."""
    touched: set[str] = field(default_factory=set)
    """The tables another writer changed since a job last wrote them."""
    newest: datetime | None = None
    """The newest time that `hourly`'s table was ever built from: sverify's boundary of the
    final buckets stays there when the source takes that row back."""
    deleted: Counter = field(default_factory=Counter)
    """The rows of final buckets that another writer deleted from `hourly`'s table, while no
    refresh recorded that: they may still be written back."""
    erased: Counter = field(default_factory=Counter)
    """Those that sverify recorded the table without: they stay gone."""
    unread: set[str] = field(default_factory=set)
    """The tables whose record names a source version that was vacuumed."""
    rewritten: bool = False
    """Whether a row was deleted, or a column added: after a vacuum, sverify can't tell
    whether a row before the watermark is late (ruling 637)."""
    jobs: dict[int, dict[str, Any]] = field(default_factory=dict)
    read: dict[int, dict[str, dict[int, bool]]] = field(default_factory=dict)
    """By job and node, the `k` of the rows that the job's query source has read
    since it was built, and since any job last wrote the node's table. The job
    stores them there though the query drops them. False: another job has written
    a table since, so this one may start again from the records and forget them,
    as a restarted one does."""
    last: str = "the start"
    """The last event before a refresh."""
    unsaid: bool = False
    """Whether the source dropped rows and no record of `hourly`'s table counts them yet."""
    anew: dict[int, Literal["new", "crashed", "again"]] = field(default_factory=dict)
    """The jobs that may compute `hourly` again, not go on from their rows, and
    why: since their last refresh of it they were built, a fault stopped them, or
    the source was created again."""
    wrong: list[Exception] = field(default_factory=list)
    """What the other job stored wrong within a step of this one."""
    ends: Counter = field(default_factory=Counter)
    """How often a refresh went on or stopped, by `last`."""

    # -- where things are ------------------------------------------------------

    @property
    def uri(self) -> str:
        return str(self.root / "samples")

    def out(self, node: str) -> str:
        return str(self.root / "sinks" / node)

    def catalog(self) -> Any:
        from pyiceberg.catalog.sql import SqlCatalog

        return SqlCatalog(
            "chaos",
            uri=f"sqlite:///{self.root}/catalog.db",
            warehouse=f"file://{self.root}/warehouse",
        )

    # -- the source --------------------------------------------------------------

    def create(self) -> Timeline:
        self.root.mkdir(parents=True, exist_ok=True)
        if "iceberg" in (self.source_kind, self.sink_kind):
            (self.root / "warehouse").mkdir()
            self.catalog().create_namespace("db")
        self._create([self._sample() for _i in range(2)])
        return self

    def _sample(self) -> Sample:
        self.next_k += 1
        return Sample(self.next_k - 1, self.next_k * 7 % 50)

    def _create(self, rows: list[Sample]) -> None:
        self.rows, self.tables = rows, self.tables + 1
        if self.source_kind == "delta":
            DeltaTable.create(self.uri, SAMPLES, configuration=CDF)
            write_deltalake(self.uri, table(rows), mode="append")
        elif self.source_kind == "iceberg":
            self.catalog().create_table("db.samples", schema=SAMPLES).append(table(rows))

    def _append(self, rows: list[Sample]) -> None:
        self.rows = [*self.rows, *rows]
        if self.source_kind == "delta":
            write_deltalake(self.uri, table(rows), mode="append", schema_mode="merge")
        elif self.source_kind == "iceberg":
            self.catalog().load_table("db.samples").append(table(rows))

    def _delete(self, gone: list[Sample]) -> None:
        if not gone:
            return
        self.rewritten = True
        self.rows = [r for r in self.rows if r not in gone]
        where = f"k IN ({', '.join(str(r.k) for r in gone)})"
        if self.source_kind == "delta":
            DeltaTable(self.uri).delete(where)
        elif self.source_kind == "iceberg":
            self.catalog().load_table("db.samples").delete(where)

    def arrive(self, n: int) -> None:
        self._append([self._sample() for _i in range(n)])

    def take_back(self) -> None:
        """The last row is deleted."""
        if len(self.rows) > 1:
            self._delete(self.rows[-1:])

    def expire(self) -> None:
        """The rows of the hours that are final for `hourly`'s table go."""
        read = self.built_from.get("hourly", {}).values()
        if not read:
            return
        final = max(s.ts for s in read) - LATENESS
        gone = [r for r in self.rows if r.hour + timedelta(hours=1) <= final and r in read]
        self.expired += gone
        self.unsaid = self.unsaid or bool(gone)
        self._delete(gone)

    def spoil(self) -> None:
        """A row whose value breaks a precondition."""
        self._append([Sample(self.next_k, -1)])
        self.next_k += 1

    def correct(self) -> None:
        """The bad row is deleted. A query source has read it for good, so its
        jobs start again."""
        bad = [r for r in self.rows if r.cpu < 0]
        if self.source_kind == "query" and bad:
            self.jobs.clear()
            self.expired += bad
        self._delete(bad)

    def add_column(self) -> None:
        self.columns, self.rewritten = self.columns + 1, True
        self._widen(f"note{self.columns}")

    def _widen(self, name: str) -> None:
        if self.source_kind == "delta":
            DeltaTable(self.uri).alter.add_columns(Field(name, PrimitiveType("string")))
        elif self.source_kind == "iceberg":
            from pyiceberg.types import StringType

            with self.catalog().load_table("db.samples").update_schema() as u:
                u.add_column(name, StringType())

    def create_again(self) -> None:
        """Dropped and created again with the same rows and other values, so
        its first versions carry the numbers the old table's had."""
        if self.source_kind == "delta":
            shutil.rmtree(self.uri)
        else:
            self.catalog().drop_table("db.samples")
        for job in self.jobs:
            self.anew.setdefault(job, "again")
        self._create([Sample(r.k, (r.cpu + 1) if r.cpu >= 0 else r.cpu) for r in self.rows])
        for i in range(self.columns):
            self._widen(f"note{i + 1}")

    def vacuum(self) -> None:
        """The source keeps only the files its latest version needs."""
        DeltaTable(self.uri).optimize.compact()
        DeltaTable(self.uri).vacuum(
            retention_hours=0, dry_run=False, enforce_retention_duration=False
        )
        self.unread = set(NODES)

    # -- the jobs ------------------------------------------------------------------

    def source(self, job: int) -> Any:
        if self.source_kind == "delta":
            return DeltaSource(self.uri, name="samples")
        if self.source_kind == "iceberg":
            return IcebergSource(self.catalog(), "db.samples", name="samples")
        read = self.read[job] = {n: {} for n in NODES}

        def query(since: int | None) -> pa.Table:
            new = [r for r in self.rows if since is None or r.k > since]
            for ks in read.values():
                ks.update(dict.fromkeys((r.k for r in new), True))
            return table(new)

        return from_query(
            query,
            cursor_on="k",
            name="samples",
            schema=SAMPLES,
        )

    def sink(self, node: str) -> Any:
        if self.sink_kind == "delta":
            return DeltaSink(self.out(node))
        if self.sink_kind == "iceberg":
            return IcebergSink(self.catalog(), f"db.{node}")
        if self.sink_kind == "own":
            return (KeepingSink if node == "hourly" else OwnSink)(self.out(node), node)
        return sink_from(lambda t: save(self.out(node), t), name=node)

    def job(self, i: int) -> dict[str, Any]:
        """Job `i`'s nodes, over one source; built when it first runs, and again
        after a restart."""
        if i not in self.jobs:
            source = self.source(i)
            self.anew[i] = "new"
            self.jobs[i] = {n: f(source).write(self.sink(n)) for n, f in NODES.items()}
        return self.jobs[i]

    # -- the stored tables -----------------------------------------------------------

    def _table(self, name: str) -> pa.Table | None:
        """The stored table `name`, None before it exists."""
        if self.sink_kind == "callback":
            return SAVED.get(self.out(name))
        if self.sink_kind == "iceberg":
            cat = self.catalog()
            return (
                cat.load_table(f"db.{name}").scan().to_arrow()
                if cat.table_exists(f"db.{name}")
                else None
            )
        where = self.out(name)
        return DeltaTable(where).to_pyarrow_table() if DeltaTable.is_deltatable(where) else None

    def stored(self, node: str) -> Counter | None:
        """The rows of `node`'s table, None before it exists."""
        if self.sink_kind == "own":
            rows = HELD.get(self.out(node), (None,))[0]
        elif (t := self._table(node)) is None:
            rows = None
        else:
            types = [str(f.type).removeprefix("large_") for f in t.schema]
            if types != TYPES[node]:
                raise Violation("wrong-result", "the stored types", f"{node}: {types}")
            rows = Counter(tuple(r.values()) for r in t.to_pylist())
        if rows is None or node != "totals":
            return rows
        near = Counter()
        for (host, n, cpu, load, *ends), copies in rows.items():
            near[host, n, cpu, round(load, 6), *ends] += copies
        return near

    def aside(self) -> Counter | None:
        """The `k` of the rows in `kept`'s quarantine table, None where the sink has no
        such table. It isn't there before a row is set aside."""
        if self.sink_kind in ("callback", "own"):
            return None
        if (t := self._table("kept_quarantine")) is None:
            return Counter()
        return Counter({json.loads(r["row"])["k"]: r["copies"] for r in t.to_pylist()})

    def keeps(self, node: str) -> bool:
        """Whether `node`'s table keeps rows that the source no longer has."""
        return self.source_kind == "query" or (
            node == "hourly" and self.sink_kind in ("delta", "own")
        )

    def due(self, node: str, job: int, forgot: bool = False) -> list[Sample]:
        """The rows `node`'s table is right over once `job` has written it: the
        source's now, and those the source no longer returns that the table was
        built from or that the job has read, and hasn't `forgot`."""
        read = self.read.get(job, {}).get(node, {})
        have = {
            *self.built_from.get(node, {}),
            *(k for k, sure in read.items() if sure or not forgot),
        }
        gone = {r.k: r for r in self.expired}
        return [*self.rows, *(r for k, r in gone.items() if self.keeps(node) and k in have)]

    def settle(self, node: str, job: int, wrote: bool, done: bool = True) -> bool:
        """Whether `node`'s table is right after `job` ran, and what it reflects
        then. Its quarantine is written first, so it's right too if the refresh is `done`."""
        before, now = self.seen.get(node), self.stored(node)
        self.seen[node] = now
        wrote = wrote or now != before
        right = [self.due(node, job), self.due(node, job, forgot=True)]
        # Another writer deleted each stored row that can't be computed again, so
        # nothing tells a job that computes the table again of them.
        lost = (before or Counter()) - result(node, self.rows)
        if self.source_kind == "query" and wrote and node in self.touched and not lost:
            right.append(self.rows)
        # Nothing can read an `OwnSink`, so only its record can stop a job that
        # computes it again (ruling 573, amendment A).
        unsaid = self.unsaid and job in self.anew
        if self.sink_kind == "own" and node == "hourly" and wrote and unsaid:
            right.append(self.rows)
        aside = self.aside() if node == "kept" else None
        less = self.erased if node == "hourly" else Counter()
        over = next(
            (
                r
                for r in right
                if now in (want := result(node, r), want - less)
                and (aside is None or not done or aside == Counter(s.k for s in r if s.cpu < 0))
            ),
            None,
        )
        if over is not None:
            unseen = aside is not None and not done
            self.built_from[node] = {
                r.k: r for r in over if r.cpu >= 0 or not unseen or r.k in (aside or ())
            }
            self.touched.discard(node)
            if over is self.rows and self.sink_kind == "own":
                self.expired.clear()
                self.final = False
            if node == "hourly":
                read = self.built_from[node].values()
                times = [s.ts for s in read] + ([self.newest] if self.newest else [])
                self.newest = max(times, default=None)
                self.deleted -= now or Counter()  # written back
                self.erased -= now or Counter()
                self.final |= any(
                    r.hour + timedelta(hours=1) <= max(s.ts for s in read) - LATENESS for r in read
                )
                if done:
                    self.anew.pop(job, None)
        if wrote:
            for other, read in self.read.items():
                read[node].clear()  # each job goes on from this table
                if other != job:
                    for ks in read.values():
                        ks.update(dict.fromkeys(ks, False))
        return over is not None

    def set_aside(self) -> None:
        """A refresh stopped, perhaps between `kept`'s two writes: its quarantine has
        rows then that its table was not built from yet, and keeps them."""
        aside = self.aside() or ()
        bad = {r.k: r for r in (*self.rows, *self.expired) if r.cpu < 0 and r.k in aside}
        self.built_from.setdefault("kept", {}).update(bad)

    def meddle(self, node: str) -> None:
        """Another writer deletes the first row of a stored table: of `hourly`'s, the
        oldest bucket, which the job may no longer hold."""
        rows = self.stored(node)
        if not rows:
            return
        key, first = {"kept": "k", "totals": "host", "hourly": "bucket"}[node], min(rows)[0]
        value = first.isoformat() if isinstance(first, datetime) else first
        where = f"{key} = {value!r}"
        if self.sink_kind == "delta":
            DeltaTable(self.out(node)).delete(where)
        else:
            self.catalog().load_table(f"db.{node}").delete(where)
        self.touched.add(node)
        self.seen[node] = self.stored(node)
        final = self.newest and self.newest - LATENESS - timedelta(hours=1)
        if node == "hourly" and self.sink_kind == "delta" and final and first <= final:
            self.deleted += rows - (self.seen[node] or Counter())

    def refreshed(self, todo: Any) -> dict[str, str]:
        """Refresh `todo`; how each node was written, by its name.

        A delete from final buckets is recorded with a warning (ruling 621). A refresh that
        stopped may have recorded it before it came to the warning."""
        before, stopped = self.commits(), True
        with warnings.catch_warnings(record=True) as said:
            warnings.simplefilter("always")
            try:
                done = todo.refresh(engine=self.engine)
                stopped = False
            finally:
                warned = any(DELETED in str(w.message) for w in said)
                if self.deleted and (warned or (stopped and self.commits() != before)):
                    self.erased += self.deleted - (self.stored("hourly") or Counter())
                    self.deleted.clear()
        return {w.contract.node: w.mode for w in done.writes}

    def commits(self) -> int | None:
        """The version of `hourly`'s table, while a delete from it isn't recorded."""
        return DeltaTable(self.out("hourly")).version() if self.deleted else None

    def play(self, script: list[Event]) -> None:
        play(self, script)


# -- the events ----------------------------------------------------------------------


@dataclass(frozen=True)
class Fault:
    point: str
    when: Literal["before", "after"] = "before"
    nth: int = 1
    does: Literal["raise", "interrupt", "other_job"] = "raise"
    """The call raises, or Ctrl-C arrives in it, or the other job refreshes at
    the point and the call goes on."""


@dataclass(frozen=True)
class Refresh:
    job: int = 0
    node: str | None = None
    """None: all of them, as one group."""
    fault: Fault | None = None


@dataclass(frozen=True)
class Restart:
    job: int = 0


@dataclass(frozen=True)
class Maintain:
    """The job compacts and vacuums its tables; with `between`, the other job
    refreshes right after the compaction, or right before the vacuum."""

    job: int = 0
    between: Literal["compact", "vacuum"] | None = None


@dataclass(frozen=True)
class Meddle:
    node: str = "hourly"


@dataclass(frozen=True)
class Change:
    """What happens to the source: a method of `Timeline`."""

    how: str
    n: int | None = None


type Event = Refresh | Restart | Maintain | Meddle | Change


@dataclass(frozen=True)
class Setting:
    source: SourceKind
    sink: SinkKind
    points: tuple[str, ...]
    engine: str = "duckdb"

    def world(self, root: Path) -> Timeline:
        return Timeline(root, self.source, self.sink, self.engine)

    def events(self) -> st.SearchStrategy[list[Event]]:
        """Any order of the events. Rows arrive and refreshes run most often: the
        others matter only between them."""
        # A callback sink has no record, so a job can't see that another one wrote it.
        # Nor can one go on from a sink of final buckets that it can't read.
        alone = self.sink in ("callback", "own")
        jobs = st.just(0) if alone else st.sampled_from([0, 0, 1])
        faults = st.builds(
            Fault,
            st.sampled_from(self.points),
            st.sampled_from(["before", "after"]),
            st.sampled_from([1, 1, 2, 3]),
            st.sampled_from(["raise", "interrupt", *([] if alone else ["other_job"])]),
        )
        one = st.sampled_from(sorted(NODES))
        arrive = st.builds(Change, st.just("arrive"), st.integers(1, 6))
        refresh = st.builds(Refresh, jobs, st.none() | one, st.none() | faults)
        failing = st.builds(Refresh, jobs, st.none() | one, faults)
        changes = ["expire", "spoil", "correct"]
        if self.source != "query":  # it sees new rows only
            changes += ["take_back", "add_column", "create_again"]
        if self.source == "delta":
            changes += ["vacuum"]
        other = [st.builds(Restart, jobs)]
        if self.sink == "delta":
            between = st.sampled_from([None, "compact", "vacuum"])
            other += [st.builds(Maintain, jobs, between)]
        if self.sink in ("delta", "iceberg"):  # the others can't notice it
            other += [st.builds(Meddle, one)]
        return st.lists(
            st.one_of(
                arrive,
                refresh,
                failing,
                st.builds(Change, st.sampled_from(changes)),
                *other,
            ),
            min_size=5,
            max_size=14,
        )


_DELTA = ("delta.source.changes", "delta.source.latest")
_DELTA_SINK = ("quarantine.write", *DELTA_SINK)
_ICEBERG = ("quarantine.write", "iceberg.write", "iceberg.create", "iceberg.commit")
SETTINGS: dict[str, Setting | ColumnSetting] = {
    "delta": Setting("delta", "delta", (*_DELTA, *COMMON, *_DELTA_SINK)),
    "delta-polars": Setting("delta", "delta", (*_DELTA, *COMMON, *_DELTA_SINK), "polars"),
    "query": Setting("query", "delta", (*COMMON, *_DELTA_SINK)),
    "iceberg": Setting("iceberg", "iceberg", ("iceberg.source.changes", *COMMON, *_ICEBERG)),
    "callback": Setting("delta", "callback", (*_DELTA, *COMMON, "callback.save")),
    "own": Setting("delta", "own", (*_DELTA, *COMMON, "sink.committed", "own.write")),
    "columns": ColumnSetting(),
    "columns-polars": ColumnSetting("polars"),
}


# -- playing them ------------------------------------------------------------------


def play(world: Timeline, script: list[Event]) -> None:
    """Run the events, then refresh both jobs without a fault, as they are and
    restarted. Raises `Violation` at the first table that is wrong."""
    refresh(world, Refresh())
    for event in script:
        if not isinstance(event, Refresh):
            world.last = event.how if isinstance(event, Change) else type(event).__name__.lower()
        match event:
            case Refresh():
                refresh(world, event)
            case Restart(job):
                world.jobs.pop(job, None)
            case Maintain():
                maintain(world, event)
            case Meddle(node):
                world.meddle(node)
            case Change(how, n):
                getattr(world, how)(*([] if n is None else [n]))
    world.correct()
    for _again in range(2):
        for job in (0, 1):
            # One node that stops ends its group: the others run alone.
            if not refresh(world, Refresh(job)):
                for node in NODES:
                    refresh(world, Refresh(job, node))
        world.jobs.clear()


def refresh(world: Timeline, event: Refresh) -> bool:
    """Refresh as `event` says and compare the stored tables; whether the
    refresh succeeded."""
    nodes = world.job(event.job)
    asked = [event.node] if event.node else list(NODES)
    before = world.seen.copy()
    modes: dict[str, str] = {}
    failed: BaseException | None = None
    fired = None
    with Faults() as faults:
        if (f := event.fault) is not None:
            fired = faults.arm(
                f.point,
                when=f.when,
                nth=f.nth,
                action="call" if f.does == "other_job" else f.does,
                callback=lambda: _other(world, event.job, asked),
            )
        try:
            todo = nodes[event.node] if event.node else sv.group(*nodes.values())
            modes = world.refreshed(todo)
        except (Exception, Interrupt) as e:  # noqa: BLE001
            failed = e
    if world.wrong:
        raise world.wrong[0]
    # A resume that a fault stops ends as `SinkKept` over final buckets, which quotes it.
    quoted = isinstance(failed, SinkKept) and "injected fault" in str(failed)
    crashed = failed is not None and (quoted or caused_by_crash(failed) is not None)
    if failed is not None and not crashed:
        raced = fired is not None and fired.fired and fired.action == "call"
        if not may_stop(world, failed, event.job, asked, raced):
            raise failed
    if crashed:
        world.anew[event.job] = "crashed"
    if not crashed:
        world.ends[world.last, "went on" if failed is None else type(failed).__name__] += 1
    if failed is not None and "kept" in asked:
        world.set_aside()
    for n in asked:
        # A group that stopped names no writes, though some of its nodes were written.
        idle = modes.get(n, "skipped") == "skipped" and world.stored(n) == world.seen.get(n)
        if n in world.touched and idle:
            continue  # nobody has written it since the other writer did
        due = world.due(n, event.job)
        wrote = modes.get(n, "skipped") != "skipped"
        if world.settle(n, event.job, wrote, done=failed is None):
            if wrote:
                world.unread.discard(n)
            if n == "hourly" and failed is None:
                count(world)
        elif failed is None or (world.seen[n] or Counter()) != (before.get(n) or Counter()):
            how = "succeeded" if failed is None else f"raised {failed!r}"
            raise wrong(world, n, due, f"{event}, which {how}")
    return failed is None


def wrong(world: Timeline, node: str, due: list[Sample], after: str) -> Violation:
    want, now, aside = result(node, due), world.seen[node] or Counter(), ""
    if node == "kept":
        bad = {r.k: 1 for r in due if r.cpu < 0}
        aside = f"\n  quarantined: {dict(world.aside() or {})}, not {bad}"
    return Violation(
        bag_outcome(now, want) if now != want else "wrong-quarantine",
        "stored table = fresh build",
        f"{node} after {after}\n"
        f"  missing: {dict(want - now)}\n  extra:   {dict(now - want)}{aside}",
    )


def count(world: Timeline) -> None:
    """The record of `hourly`'s table counts the rows that the source dropped
    once they were final: a later refresh that can't resume stops on it."""
    if world.sink_kind == "callback":
        return
    record = world.sink("hourly").contract()
    said = record.retention and record.retention["expired"]
    # A query source never says that a row is gone.
    due = 0 if world.source_kind == "query" else len(world.expired)
    if said is not None and said != due:
        raise Violation("wrong-result", "the record counts the expired rows", f"{said}, not {due}")
    world.unsaid = False


def _other(world: Timeline, job: int, asked: list[str]) -> None:
    """The other job refreshes the same nodes, within a step of `job`."""
    for n in asked:
        world.seen[n] = world.stored(n)  # `job` may have written it already
        try:
            done = world.refreshed(world.job(1 - job)[n])
        except (SinkKept, PreconditionError, ConcurrentWriteError) as e:
            if not may_stop(world, e, 1 - job, [n], raced=True):
                world.wrong.append(e)
            continue
        wrote = any(mode != "skipped" for mode in done.values())
        if n in world.touched and not wrote:
            continue  # nobody has written it since the other writer did
        due = world.due(n, 1 - job)
        if not world.settle(n, 1 - job, wrote):
            world.wrong.append(wrong(world, n, due, f"job {1 - job} within a step of {job}"))


def may_stop(world: Timeline, e: BaseException, job: int, asked: list[str], raced: bool) -> bool:
    """Whether a rule asks for the stop `e`: a row breaks a precondition, or
    may break it after a vacuum (ruling 637); another job wrote the table during the
    refresh; or a table holds a row that can't be computed again (ruling 573, Q1):
    its source or its sink keeps rows that are gone, and a stored row isn't in the
    view of the source as it is now. sverify also stops, whatever the source
    still holds, where another writer changed a table of final buckets, or a new
    job can't read the source version that its record names (F464). Final
    buckets in a sink that can't be read back
    stop a job that computes them again (`Timeline.anew`): the source was created
    again or dropped a row, or the sink's record can't say whether it did. A fault alone
    is no reason (ruling 634)."""
    if isinstance(e, PreconditionError):
        unknown = world.rewritten and "may be old rows" in str(e)
        return unknown or any(r.cpu < 0 for r in world.rows)
    if isinstance(e, ConcurrentWriteError):
        return raced
    if world.sink_kind == "own":
        if "hourly" not in asked or job not in world.anew:
            return False
        if isinstance(e, SinkKept):  # a `ValueError` too
            record = world.sink("hourly").contract()
            unknown = not record.retention or record.retention["expired"] is None
            return unknown or (world.final and (bool(world.expired) or world.tables > 1))
        must = isinstance(e, ValueError) and "the sink must be rewritten" in str(e)
        return must and world.final and world.tables > 1
    return isinstance(e, SinkKept) and any(
        world.keeps(n)
        and (
            (n == "hourly" and n in world.touched)
            or (n == "hourly" and n in world.unread and world.final)
            or (world.stored(n) or Counter()) - result(n, world.rows)
        )
        for n in asked
    )


def maintain(world: Timeline, event: Maintain) -> None:
    for n, node in world.job(event.job).items():
        before = world.seen.get(n)
        with Faults() as faults:
            if event.between:
                faults.arm(
                    f"delta.{event.between}",
                    when="after" if event.between == "compact" else "before",
                    action="call",
                    callback=lambda n=n: _other(world, event.job, [n]),
                )
            try:
                node.sink.maintain(vacuum_retention=timedelta(0))
            except CommitFailedError:
                if event.between is None:
                    raise
        if world.wrong:
            raise world.wrong[0]
        if not world.settle(n, event.job, False) and (now := world.seen[n]) != before:
            raise Violation("wrong-result", "maintenance keeps the rows", f"{n}: {before} → {now}")


# -- what is known ------------------------------------------------------------------


@dataclass(frozen=True)
class Known:
    """The events of an issue, the setting it shows in, whether a random
    script that failed had them too, other orders that lead to it, and how
    often to play them, where they fail only now and then."""

    setting: str
    script: tuple[Any, ...]
    also: Callable[[list[Event], Exception], bool] = lambda script, e: False
    others: tuple[tuple[Any, ...], ...] = ()
    tries: int = 1


def _two_jobs(script: list[Event]) -> bool:
    return any(
        x.job == 1 or (x.fault is not None and x.fault.does == "other_job")
        if isinstance(x, Refresh)
        else isinstance(x, Maintain) and x.between is not None
        for x in script
    )


#: Issues still open: their scripts fail, and the explorer looks past them.
#: A fix moves its entry to `FIXED`.
OPEN = {
    # A table created again: its rows are before the old one's watermark.
    5917: Known(
        "delta",
        (Change("arrive", 2), Refresh(), Change("create_again"), Refresh()),
        lambda script, e: (
            isinstance(e, PreconditionError)
            and "arrives_within" in str(e)
            and Change("create_again") in script
        ),
    ),
    # A job that goes on from the other one's record takes purged rows for late ones.
    6494: Known(
        "query",
        (
            Change("arrive", 1),
            Change("arrive", 1),
            Change("arrive", 1),
            Restart(),
            Refresh(node="kept"),
            Change("arrive", 6),
            Change("arrive", 5),
            Refresh(1, "hourly", Fault("quarantine.write", "after", 2, "interrupt")),
            Change("expire"),
        ),
        lambda script, e: (
            isinstance(e, PreconditionError)
            and "violate arrives_within" in str(e)
            and Change("expire") in script
            and _two_jobs(script)
        ),
    ),
    # The stop names an earlier release, and the source may still have every row.
    6495: Known(
        "delta",
        (
            Change("create_again"),
            Change("arrive", 2),
            Refresh(fault=Fault("delta.merge")),
            Change("arrive", 1),
            Change("vacuum"),
            Restart(),
        ),
        lambda script, e: (
            isinstance(e, SinkKept)
            and "that an earlier release dropped into it" in str(e)
            and Change("create_again") in script
        ),
    ),
    6041: Known(
        "delta-polars",
        (Change("spoil"), Change("add_column"), Restart(), Refresh(node="hourly")),
        lambda script, e: isinstance(e, UnsupportedError) and Change("add_column") in script,
    ),
}

#: Issues that are fixed: their scripts pass.
FIXED = {
    # Another writer's delete is recorded, with a warning (ruling 621).
    5759: Known(
        "delta",
        (Change("arrive", 9), Refresh(), Meddle("hourly"), Change("arrive", 1), Refresh()),
        others=(
            (
                Change("arrive", 9),
                Refresh(),
                Meddle("hourly"),
                Change("arrive", 1),
                Refresh(),
                Restart(),
                Change("arrive", 3),
                Refresh(),
            ),
            # Recorded by a refresh that stopped before its warning.
            (
                Change("arrive", 9),
                Refresh(),
                Meddle("hourly"),
                Refresh(fault=Fault("delta.write", when="after")),
                Change("arrive", 1),
                Refresh(),
            ),
            # The source takes back the row that made the bucket final.
            (
                Change("arrive", 9),
                Refresh(),
                Change("take_back"),
                Refresh(),
                *[Meddle("hourly")] * 4,
                Refresh(),
            ),
            # Two deletes, each with a warning of its own.
            (
                Change("arrive", 9),
                Refresh(),
                Meddle("hourly"),
                Change("arrive", 1),
                Refresh(),
                Meddle("hourly"),
                Change("arrive", 1),
                Refresh(),
            ),
        ),
    ),
    6275: Known("own", (Change("create_again"), Refresh())),
    6318: Known("own", (Restart(), Refresh(node="hourly", fault=Fault("state.put", nth=3)))),
    5731: Known(
        "delta",
        (Change("create_again"), Refresh(1, "kept"), Change("arrive", 3), Refresh(0, "kept")),
        # The other job refreshes while this one maintains the table.
        others=(
            (
                Change("create_again"),
                Maintain(between="compact"),
                Change("arrive", 3),
                Refresh(0, "kept"),
            ),
        ),
    ),
    5761: Known(
        "callback",
        (
            Change("arrive", 1),
            Refresh(fault=Fault("callback.save", "after")),
            Change("take_back"),
            Refresh(),
        ),
    ),
    5864: Known(
        "delta",
        (Change("arrive", 6), Refresh(1), Change("expire"), Refresh()),
        # The other job refreshes while this one maintains the table.
        others=((Change("arrive", 3), Maintain(between="compact"), Change("expire")),),
    ),
    5865: Known(
        "own",
        (
            Change("arrive", 6),
            Refresh(),
            Change("expire"),
            Refresh(),
            Restart(),
            Change("arrive", 1),
        ),
    ),
    # A filter that had ruled a file out, before its columns changed names.
    5732: Known(
        "columns",
        (Append(((4, 0),)), Run("filtered"), Alter("onto"), Run("filtered")),
        others=((Append(((4, 0),)), Run("where"), Alter("onto"), Run("where")),),
    ),
    5972: Known(
        "delta",
        (
            Change("arrive", 5),
            Maintain(1, between="vacuum"),
            Meddle("totals"),
            Maintain(between="compact"),
            Change("arrive", 5),
        ),
        tries=20,  # two of five failed: the engine adds doubles up in an order of its own
    ),
    6050: Known(
        "iceberg",
        (Change("create_again"), Change("add_column"), Refresh()),
    ),
    6089: Known(
        "delta",
        (
            Change("create_again"),
            Refresh(node="kept", fault=Fault("state.put", nth=2)),
            Refresh(node="kept"),
        ),
    ),
    5811: Known(
        "delta",
        (
            Change("arrive", 9),
            Refresh(),
            Change("expire"),
            Refresh(node="hourly", fault=Fault("engine.run")),
            Refresh(node="hourly"),
        ),
    ),
    6026: Known(
        "delta",
        (Change("create_again"), Refresh(fault=Fault("delta.txn", "after"))),
    ),
    5766: Known(
        "delta",
        (Change("arrive", 1), Refresh(1), Change("arrive", 1), Maintain(0, "compact"), Restart()),
    ),
    5729: Known(
        "delta",
        (Refresh(), Change("create_again"), Refresh(node="kept"), Refresh(node="totals")),
    ),
    5793: Known(
        "delta",
        (Change("arrive", 1), Change("vacuum"), Change("add_column"), Refresh(), Restart()),
    ),
    5412: Known(
        "query",
        (
            Change("arrive", 9),
            Refresh(),
            Change("arrive", 1),
            Refresh(node="totals"),
            Change("expire"),
            Restart(),
            Change("arrive", 1),
            Refresh(node="kept"),
            Refresh(node="totals"),
        ),
    ),
    5812: Known(
        "delta",
        (Change("arrive", 2), Refresh(), Change("vacuum"), Refresh()),
        # Rows that came before the vacuum: the change feed's files are gone too.
        others=(
            (Change("arrive", 2), Refresh(), Change("arrive", 1), Change("vacuum"), Refresh()),
        ),
    ),
    6264: Known(
        "query",
        (Change("spoil"), Refresh(node="kept"), Change("correct"), Refresh(node="kept")),
        # The bad row leaves the source as it drops old rows, too.
        others=((Change("spoil"), Refresh(), Change("expire"), Restart(), Refresh()),),
    ),
}


def known(script: list[Event], e: Exception) -> int | None:
    """The open issue whose events a failed script had."""
    return next((issue for issue, k in OPEN.items() if k.also(script, e)), None)
