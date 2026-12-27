"""An Iceberg source whose columns change, for the explorer (`_events`).

An Iceberg column is a field with an id, and its name can go to another field:
the names and types stay as they were, and each stored row means something
else. A `ColumnTable` is one table of three numbers, five nodes over it, each
stored in a table of its own, and a job that refreshes them one at a time. Most
events change the columns, and files have one to three rows, so that a filter
can skip a file by its statistics, and has to read it again once the names moved
(#5732, #5733).

Right is what plain Python gives over a pyiceberg scan of the table, which reads
nothing through sverify.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pyarrow as pa
from hypothesis import strategies as st

import sverify as sv
from _ledger import Violation, bag_outcome
from sverify.io import IcebergSink, IcebergSource

#: `x` comes last, so that `Alter("onto")` leaves the names in their order too.
COLUMNS = pa.schema([(c, pa.int64()) for c in ("k", "y", "x")])


@sv.transform()
def plain(t: Any) -> Any:
    return t.select("k", "x", "y")


@sv.transform()
def filtered(t: Any) -> Any:
    return t.filter(t.y > 3).select("k", "y")


@sv.transform()
def sums(t: Any) -> Any:
    return t.group_by("x").aggregate(n=t.count(), s=t.y.sum())


@sv.transform()
def tops(t: Any) -> Any:
    return t.group_by("x").aggregate(top=t.y.max())


Name = Literal["plain", "filtered", "where", "sums", "tops"]
#: Each node's transform, and the `where` of its source.
VIEWS: dict[str, tuple[Any, str | None]] = {
    "plain": (plain, None),
    "filtered": (filtered, None),
    "where": (plain, "y > 3"),
    "sums": (sums, None),
    "tops": (tops, None),
}


def result(node: str, rows: list[dict[str, Any]]) -> Counter:
    """What `node` gives over `rows`."""
    if node == "plain":
        return Counter((r["k"], r["x"], r["y"]) for r in rows)
    if node in ("filtered", "where"):
        over = [r for r in rows if r["y"] is not None and r["y"] > 3]
        return result("plain", over) if node == "where" else Counter((r["k"], r["y"]) for r in over)
    groups: dict[Any, list[Any]] = defaultdict(list)
    for r in rows:
        groups[r["x"]].append(r["y"])
    out: list[tuple[Any, ...]] = []
    for x, ys in groups.items():
        some = [y for y in ys if y is not None]
        if node == "sums":
            out.append((x, len(ys), sum(some) if some else None))
        else:
            out.append((x, max(some, default=None)))
    return Counter(out)


# -- the events ----------------------------------------------------------------------


@dataclass(frozen=True)
class Append:
    """A file of these `(x, y)`."""

    rows: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Delete:
    """The row `k` goes, if there is one."""

    k: int


@dataclass(frozen=True)
class Alter:
    """The columns change: `x` or `y` is dropped and added again, they swap
    names, `x` takes the name of a dropped `y` and a new `x` comes, or the table
    gains a column."""

    how: Literal["again_x", "again_y", "swap", "onto", "widen"]


@dataclass(frozen=True)
class Run:
    """The job refreshes one node."""

    node: Name = "filtered"
    audit: bool = False


@dataclass(frozen=True)
class NewJob:
    """The job starts again."""


ColumnEvent = Append | Delete | Alter | Run | NewJob


@dataclass
class ColumnTable:
    root: Path
    engine: str = "duckdb"
    next_k: int = 0
    altered: int = 0
    nodes: dict[str, Any] = field(default_factory=dict)
    last: str = "the start"
    """The last event before a refresh."""
    ends: Counter = field(default_factory=Counter)
    """How refreshes ended, by `last`."""

    def create(self) -> ColumnTable:
        from pyiceberg.catalog.sql import SqlCatalog

        self.root.mkdir(parents=True)
        self.catalog = SqlCatalog(
            "columns", uri=f"sqlite:///{self.root}/catalog.db", warehouse=f"file://{self.root}"
        )
        self.catalog.create_namespace("db")
        self.catalog.create_table("db.t", schema=COLUMNS)
        self.append(((5, 0),))  # the filter `y > 3` skips this file
        self.append(((1, 5),))
        return self

    def rows(self, table: str) -> list[dict[str, Any]]:
        return self.catalog.load_table(table).scan().to_arrow().to_pylist()

    def append(self, rows: tuple[tuple[int, int], ...]) -> None:
        table = self.catalog.load_table("db.t")
        names = table.schema().column_names
        new = []
        for x, y in rows:
            new.append({"k": self.next_k, "x": x, "y": y})
            self.next_k += 1
        schema = pa.schema([(c, pa.int64()) for c in names])
        table.append(pa.Table.from_pylist(new, schema=schema))

    def alter(self, how: str) -> None:
        from pyiceberg.types import LongType

        def step(**change: Any) -> None:
            with self.catalog.load_table("db.t").update_schema(
                allow_incompatible_changes=True
            ) as update:
                for old, new in change.items():
                    if new is None:
                        update.delete_column(old)
                    elif new is LongType:
                        update.add_column(old, LongType())
                    else:
                        update.rename_column(old, new)

        self.altered += 1
        if how == "swap":
            step(x="z")
            step(y="x")
            step(z="y")
        elif how == "onto":
            step(y=None)
            step(x="y")
            step(x=LongType)
        elif how == "widen":
            step(**{f"n{self.altered}": LongType})
        else:
            column = how.removeprefix("again_")
            step(**{column: None})
            step(**{column: LongType})

    def refresh(self, name: str, audit: bool) -> None:
        if name not in self.nodes:
            view, where = VIEWS[name]
            source = IcebergSource(self.catalog, "db.t", name="t", where=where)
            self.nodes[name] = view(source).write(IcebergSink(self.catalog, f"db.{name}"))
        write = self.nodes[name].refresh(engine=self.engine, audit=audit).writes[0]
        self.ends[self.last, write.mode] += 1
        now = Counter(tuple(r.values()) for r in self.rows(f"db.{name}"))
        want = result(name, self.rows("db.t"))
        if now != want:
            raise Violation(
                bag_outcome(now, want),
                "stored table = fresh build",
                f"{name} after {self.last}\n"
                f"  missing: {dict(want - now)}\n  extra:   {dict(now - want)}",
            )

    def play(self, script: list[ColumnEvent]) -> None:
        """Run the events, then refresh every node, by this job and a new one."""
        for node in VIEWS:
            self.refresh(node, False)
        for event in script:
            match event:
                case Append(rows):
                    self.append(rows)
                case Delete(k):
                    if k < self.next_k:
                        self.catalog.load_table("db.t").delete(f"k = {k}")
                case Alter(how):
                    self.alter(how)
                case Run(node, audit):
                    self.refresh(node, audit)
                case NewJob():
                    self.nodes.clear()
            if not isinstance(event, Run):
                self.last = event.how if isinstance(event, Alter) else type(event).__name__.lower()
        for _again in range(2):
            for node in VIEWS:
                self.refresh(node, False)
            self.nodes.clear()


@dataclass(frozen=True)
class ColumnSetting:
    engine: str = "duckdb"

    def world(self, root: Path) -> ColumnTable:
        return ColumnTable(root, self.engine)

    def events(self) -> st.SearchStrategy[list[ColumnEvent]]:
        number = st.integers(0, 9)
        alter = st.builds(Alter, st.sampled_from(["again_x", "again_y", "swap", "onto", "widen"]))
        node = st.sampled_from(["filtered", "where", *VIEWS])  # a filter skips files
        run = st.builds(Run, node, st.sampled_from([False, False, False, True]))
        append = st.builds(
            Append, st.lists(st.tuples(number, number), min_size=1, max_size=3).map(tuple)
        )
        other = [st.builds(Delete, st.integers(0, 12)), st.just(NewJob())]
        return st.lists(
            st.one_of(append, append, alter, alter, run, run, *other), min_size=4, max_size=14
        )
