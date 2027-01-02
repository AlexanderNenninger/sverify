"""A view's state as parts of Parquet files, for every engine that writes and
reads Parquet itself (#173 N6, #1329, N14).

A state (`PartsState`) is a list of parts: directories of Parquet files, each
with its own lifetime (a part is deleted once no handle holds it), and the
Arrow schema of the weighted table they hold. The table is the sum of the
parts: their union, with the weights of equal rows added. A merge with `keep`
writes the change as a new part and leaves the others where they are, so a
refresh costs the change and not the state. The Lean merge plan (`Store.merge`:
union, group by every column, add the weights, drop zeros) adds the parts up:

- when something reads the table: `view`, `attach`, `to_arrow`, `retire`,
  and `has_negative` unless the parts alone answer (below). No row and no
  answer that needs the sum leaves a state whose parts are not added up;
- when the parts passed a bound (`PartsState.needs_compaction`): the rows
  added since the last time hold as many rows as that sum, or there are more
  than `MAX_PARTS` parts. The files on disk then stay within about twice the
  consolidated state.

An operation that is linear in the weights runs on the parts as they are:
`negated`, the key filters of `with_keys` and `without_keys` (a filter of an
added-up state stays added up) and `expanded`. Where every weight of every
part is positive, a row is as many copies as its weights add up to. Otherwise
`expanded` is computed when read (`Expanded`): the merge plan adds up only
the rows equal to one with a negative weight, and the rest are copied as they
lie. A delete of a source's rows stays a part of its own (ruling 459): the
store checks it against the rows it deletes and marks the part `checked`, so
`has_negative` answers without adding the parts up. A weight sum
that leaves 64 bits is raised at the merge that adds the parts up, which can
be later than the refresh that caused it; no answer that needs the sum comes from such a state.
The plan is the one definition of row equality: nothing else adds weights.

An engine supplies a `Backend`: the frames it computes lazily, writing one as
a part, reading parts as they lie, and running the merge plan over two
frames, with a few small frame operations. `PartsStore` is the rest.

The state location is where the parts are: a temporary directory for a local
session, else `SVERIFY_STATE_LOCATION`, a directory or a URI (`s3://bucket/state`,
`hdfs://...`) that every executor and the driver read and write. A part's
row count and weight range come from its Parquet footers, which the driver
reads where it can see the files; elsewhere, as on a cluster, the backend measures them.
Every write leaves a file, so a listing without one is no empty part (`part_files`).
"""

from __future__ import annotations

import atexit
import contextlib
import glob
import os
import shutil
import socket
import tempfile
import threading
import uuid
import weakref
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from sverify._plugins import Store
from sverify._scan import Native, _q
from sverify._store import State
from sverify._threads import holding
from sverify._weighted import WEIGHT, weighted_schema

if TYPE_CHECKING:
    import duckdb

#: More parts than this are added up.
MAX_PARTS = 16

_DIR: str | None = None
#: Makes `_DIR` once, however many threads ask (`state_dir`).
_DIR_LOCK = threading.Lock()

#: The file each run directory's process holds locked for its whole life.
_LOCK = ".lock"

#: The open, locked `_LOCK` of this process's run directory.
_HELD: Any = None


def in_process(pid: int, remove: Callable[..., object], *args: object) -> None:
    """`remove(*args)` in the process `pid` only: a forked child inherits its
    parent's exit handlers and finalizers, and the files are the parent's."""
    if os.getpid() == pid:
        remove(*args)


def _locked(path: str) -> Any:
    """`path`'s `_LOCK`, opened and locked without waiting; None where
    another process holds it, it is missing, or the system has no `flock`
    (Windows). The kernel frees the lock when its process ends, however it
    ends, and in every process-id namespace on the host."""
    try:
        import fcntl
    except ImportError:
        return None
    try:
        f = open(os.path.join(path, _LOCK), "rb")  # noqa: SIM115 - held while the lock is
    except OSError:
        return None
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _sweep(parent: str, prefix: str) -> None:
    """Removes the run directories in `parent` named `<prefix>...` whose
    lock no process holds: what a process that crashed left behind."""
    with contextlib.suppress(OSError):
        for name in os.listdir(parent):
            path = os.path.join(parent, name)
            if name.startswith(prefix) and (lock := _locked(path)) is not None:
                shutil.rmtree(path, ignore_errors=True)
                lock.close()


def _run_dir(parent: str, prefix: str) -> str:
    """A new run directory `<prefix>...` in `parent`, its lock held by this
    process. It is locked under a name no sweep matches and only then
    renamed, so no sweep sees it unlocked. Where the lock fails (NFS can run out
    of them) it is `unlocked-<prefix>...`, which no sweep matches either: another
    process whose locks work would take this one for crashed (#5826)."""
    global _HELD
    hidden = tempfile.mkdtemp(prefix=f".{prefix}", dir=parent)
    with open(os.path.join(hidden, _LOCK), "wb"):
        pass
    _HELD = _locked(hidden)
    name = os.path.basename(hidden)[1:]
    path = os.path.join(parent, name if _HELD is not None else f"unlocked-{name}")
    os.rename(hidden, path)
    return path


@holding(lambda: _DIR_LOCK)
def state_dir() -> str:
    """This process's run directory in the state location
    (`SVERIFY_STATE_LOCATION`, else the system's temporary directory),
    removed at exit. The process holds a lock in it while it runs, so the
    next process on the host removes the run directories a crashed one
    left, where the system has `flock` (#3748); a URI is the engine's to create, and what a
    crash leaves there stays. A forked child makes a directory of its own
    and leaves its parent's."""
    global _DIR
    if _DIR is not None:
        return _DIR
    host = socket.gethostname().replace("-", "_")
    given = os.environ.get("SVERIFY_STATE_LOCATION", "").strip().rstrip("/")
    if given and "://" in given:
        _DIR = f"{given}/run-{host}-{os.getpid()}-{uuid.uuid4().hex}"
        return _DIR
    parent, prefix = (given, "run-") if given else (tempfile.gettempdir(), "sverify-state-")
    # Spark resolves a relative path in the directory it started in, Python in the one the
    # process is in now (#5832).
    parent = os.path.abspath(parent)
    os.makedirs(parent, exist_ok=True)
    # This host's run directories only: on a location several hosts mount,
    # a lock may be held only where it was taken (NFSv3, SMB, FUSE).
    _sweep(parent, f"{prefix}{host}-")
    _DIR = _run_dir(parent, f"{prefix}{host}-{os.getpid()}-")
    atexit.register(in_process, os.getpid(), shutil.rmtree, _DIR, True)
    return _DIR


def _forked() -> None:
    """In a forked child: a run directory of its own, and a lock that no
    thread of the parent holds."""
    global _DIR, _DIR_LOCK
    _DIR, _DIR_LOCK = None, threading.Lock()


if hasattr(os, "register_at_fork"):  # not on Windows
    os.register_at_fork(after_in_child=_forked)


def new_part_path() -> str:
    """A fresh directory name in the state location (the backend writes it)."""
    return os.path.join(state_dir(), f"part-{uuid.uuid4().hex}")


def write_part(backend: Backend, frame: Any, schema: pa.Schema, *, merged: bool = False) -> Part:
    """A new part: the backend writes `frame` to a fresh directory of the
    state location. A write that fails leaves no directory behind."""
    path = new_part_path()
    try:
        written = backend.write(frame, schema, path, merged=merged)
        return Part(path, schema, backend, written=written)
    except BaseException:
        backend.remove(path)
        raise


def part_files(directory: str, prefix: str = "") -> list[str]:
    """The Parquet files named `<prefix>...` that an engine wrote in `directory`. A write leaves at
    least one, also of no rows, so a directory that can't be read or lists none is an error
    (`OSError`), never an empty part (#5803)."""
    with os.scandir(directory) as entries:
        names = sorted(e.name for e in entries)
    files = [n for n in names if n.startswith(prefix) and n.endswith(".parquet") and n[0] != "."]
    if not files:
        raise FileNotFoundError(f"{directory} lists no Parquet file, and a write leaves one")
    return [os.path.join(directory, n) for n in files]


class Backend(ABC):
    """What an engine supplies. A frame is the engine's lazy table; the
    schema is the Arrow schema of a weighted table, with `WEIGHT` where it has
    one."""

    @abstractmethod
    def write(
        self, frame: Any, schema: pa.Schema, path: str, *, merged: bool = False
    ) -> int | None:
        """`frame` (the columns of `schema`, by position, in its types)
        written to the directory `path`. `merged`: the frame is the merge
        plan's result, whose weight sum may have left 64 bits (raise it).
        Returns how many rows the engine wrote, which the part's files must
        hold (`Part`), or None where the engine doesn't say."""

    @abstractmethod
    def read(self, parts: Sequence[Part], schema: pa.Schema) -> Any:
        """The union of the parts as they lie, in the columns of `schema`."""

    @abstractmethod
    def run(self, plan: str, schema: pa.Schema, a: Any, b: Any) -> Any:
        """The merge plan over the frames `a` and `b`, with the names of
        `schema`."""

    @abstractmethod
    def arrow(self, frame: Any, schema: pa.Schema, *, merged: bool = False) -> pa.Table:
        """`frame` collected as an Arrow table in `schema`."""

    @abstractmethod
    def frame(self, table: pa.Table) -> Any:
        """An Arrow table as a frame."""

    @abstractmethod
    def measure(self, path: str, weighted: bool) -> tuple[int, int | None, int | None]:
        """A part's rows and weight range, where the driver cannot read its
        footers."""

    def write_files(self, frame: Any, schema: pa.Schema, directory: str) -> list[str] | None:
        """`frame` (the columns of `schema`, by position) written as Parquet
        files in `directory`, which the backend creates, never clearing one
        that exists: a sink's files (`Store.write_files`). Returns the
        files. Default: None, where the engine writes none."""
        return None

    def kept_off_driver(self) -> str | None:
        """Why a whole state must not be read into the driver, where the
        session keeps it elsewhere (a cluster), else None: the driver may
        add a state up when no merge plan does (`sverify._state.Merger`), and
        list and read a part's files (`Part`)."""
        return None

    def remove(self, path: str) -> None:
        """Deletes a part's directory. The default is a local directory; a
        backend that writes to a URI deletes it there."""
        with contextlib.suppress(OSError):
            shutil.rmtree(path)

    def sized(self, parts: Sequence[Part]) -> AbstractContextManager[None]:
        """What the engine sets for the run that adds `parts` up, such as the
        number of its shuffle partitions for their size. The default sets
        nothing."""
        return nullcontext()

    @abstractmethod
    def with_weight(self, frame: Any, weight: int) -> Any:
        """`frame` with a `WEIGHT` column of `weight` appended."""

    @abstractmethod
    def negate(self, frame: Any) -> Any:
        """`frame` with its weights negated."""

    @abstractmethod
    def union(self, a: Any, b: Any) -> Any:
        """The rows of the frames `a` and `b` (the same columns) as they lie."""

    @abstractmethod
    def copies(self, frame: Any, names: Sequence[str]) -> Any:
        """The columns `names` of `frame`, each row as many times as its
        weight (every weight is at least 1)."""

    @abstractmethod
    def filtered(
        self, left: Any, schema: pa.Schema, columns: Sequence[str], keys: Any, *, anti: bool
    ) -> Any:
        """The rows of `left` whose `columns` are (or, `anti`, are not) among
        the rows of the frame `keys`. NaN is one value, `-0.0` is `0.0` and
        NULL equals NULL."""

    @abstractmethod
    def split(self, frame: Any, column: str, cutoff: Any) -> tuple[int, Any]:
        """How many distinct values of `column` are at most `cutoff` in
        `frame`, and the rows above it."""

    @abstractmethod
    def duplicates(
        self, frame: Any, schema: pa.Schema, cols: Sequence[str], limit: int
    ) -> tuple[int, pa.Table]:
        """How many copies beyond the first the keys `cols` of `frame` have,
        and up to `limit` of its rows whose key occurs more than once, in
        `schema`. Keys are equal as rows are: NULLs equal, one NaN, `-0.0`
        is `0.0`."""


def footers(files: list[str], weighted: bool) -> tuple[int, int | None, int | None]:
    """The rows and the weight range of Parquet files, from their footers."""
    rows, low, high = 0, None, None
    for f in files:
        pf = pq.ParquetFile(f)
        meta = pf.metadata
        rows += meta.num_rows
        if not weighted or meta.num_rows == 0:
            continue
        # Row groups hold leaves: a nested column before the weight has several (#3754).
        leaves = pf.metadata.schema
        i = next(j for j in range(len(leaves)) if leaves.column(j).path == WEIGHT)
        for g in range(meta.num_row_groups):
            s = meta.row_group(g).column(i).statistics
            if s is None or not s.has_min_max:
                raise LookupError("no statistics")
            low = s.min if low is None else min(low, s.min)
            high = s.max if high is None else max(high, s.max)
    return rows, low, high


class Part:
    """A directory of Parquet files, deleted with its last holder in the
    process that made this object.

    Attributes:
        path: The directory.
        rows: How many rows it holds.
        low: The least weight in it, None if it has no weight column.
        high: The greatest weight in it, None if it has none.
        checked: A part with a negative weight that was checked against
            every part before it: added to them, no weight is negative
            (a delete, ruling 459). It answers `has_negative` only.

    Args:
        written: How many rows the engine says it wrote there, None where it
            doesn't say.

    Raises:
        OSError: The files hold another number of rows, such as where one of
            them is damaged and the engine leaves it out (#5855).
    """

    def __init__(
        self, path: str, schema: pa.Schema, backend: Backend, *, written: int | None = None
    ):
        self.path = path
        self.checked = False
        weakref.finalize(self, in_process, os.getpid(), backend.remove, path)
        weighted = WEIGHT in schema.names
        if "://" not in path and backend.kept_off_driver() is None:
            try:
                self.rows, self.low, self.high = footers(part_files(path), weighted)
                if written in (None, self.rows):
                    return
            except (OSError, ValueError, LookupError):
                pass
        self.rows, self.low, self.high = backend.measure(path, weighted)
        if written not in (None, self.rows):
            raise OSError(
                f"the state in {path} has {self.rows} rows where the engine wrote {written}: "
                "a file is missing or damaged, or the engine doesn't see all of them. "
                "Set SVERIFY_STATE_LOCATION to a location that the driver and every executor "
                "read and write, and refresh again"
            )


class Lazy:
    """A weighted table the engine has not computed yet (a run's result,
    weights set on one, a state's rows as they lie): a frame and its Arrow
    schema. Nothing is added up in it; a merge writes it as a part."""

    def __init__(self, frame: Any, schema: pa.Schema, backend: Backend):
        self.frame, self.schema, self.backend = frame, schema, backend

    def view(self, *_: Any) -> Any:
        return self.frame

    def to_arrow(self) -> pa.Table:
        """The rows collected, for a reader that takes Arrow (a retention
        view's snapshot fallback, #4321)."""
        return self.backend.arrow(self.frame, self.schema)


class PartsState(Native):
    """A weighted table held as parts of Parquet files.

    Attributes:
        parts: The parts; the table is their sum.
        schema: The table's Arrow schema, with `WEIGHT` where it has one.
        backend: The engine that wrote them.
        plan: The merge plan that adds the parts up.
        consolidated: Whether the parts are added up already (one part, equal
            rows once, no zero weight).
        base: Whether the first part is an added-up state that the others
            came after.
    """

    def __init__(
        self,
        parts: Sequence[Part],
        schema: pa.Schema,
        backend: Backend,
        *,
        plan: str | None = None,
        consolidated: bool = False,
        base: bool = False,
    ):
        self.parts, self.schema, self.backend = tuple(parts), schema, backend
        self.plan, self.base = plan, base
        # Plain rows (no weight column) have nothing to add up.
        self.consolidated = consolidated or WEIGHT not in schema.names

    def retyped(self, schema: pa.Schema) -> PartsState:
        """These plain rows with the types of `schema`, which has the same columns."""
        return PartsState(self.parts, schema, self.backend)

    def raw(self) -> Any:
        """The union of the parts as they lie, in the state's columns."""
        if not self.parts:
            return self.backend.frame(self.schema.empty_table())
        return self.backend.read(self.parts, self.schema)

    def needs_compaction(self) -> bool:
        """The parts are added up when they are many, or when the rows added
        since the base are as many as the base holds."""
        if self.consolidated:
            return False
        if len(self.parts) > MAX_PARTS:
            return True
        if not self.base or not self.parts[0].rows:
            return False
        return sum(p.rows for p in self.parts[1:]) >= self.parts[0].rows

    def consolidate(self) -> PartsState:
        """Adds the parts up by the merge plan, into one part (in place)."""
        if self.consolidated:
            return self
        assert self.plan is not None, (
            "parts that are not added up come with the plan that adds them"
        )
        with self.backend.sized(self.parts):
            frame = self.backend.run(
                self.plan, self.schema, self.raw(), self.backend.frame(self.schema.empty_table())
            )
            part = write_part(self.backend, frame, self.schema, merged=True)
        self.parts = (part,)
        self.consolidated = self.base = True
        return self

    def range(self) -> tuple[int | None, int | None]:
        """The least and the greatest weight over the parts."""
        lows = [p.low for p in self.parts if p.low is not None]
        highs = [p.high for p in self.parts if p.high is not None]
        return (min(lows) if lows else None, max(highs) if highs else None)

    def positive(self) -> bool:
        """Every weight of every part is positive, so the weights of equal
        rows add up to a positive weight."""
        low, _ = self.range()
        return low is None or low > 0

    def negative_parts(self) -> list[Part]:
        """The parts that hold a negative weight."""
        return [p for p in self.parts if p.low is not None and p.low < 0]

    def view(self, *_: Any) -> Any:
        """The table as a frame over its files (added up first)."""
        return self.consolidate().raw()

    def attach(
        self, db: duckdb.DuckDBPyConnection, name: str, *, table: bool = False
    ) -> Callable[[], None]:
        self.consolidate()
        kind = "TABLE" if table else "VIEW"
        if self.parts:
            cols = ", ".join(_q(c) for c in self.schema.names)
            body = f"SELECT {cols} FROM {_read(self.parts)}"
        else:
            body = (
                "SELECT "
                + ", ".join(f"NULL AS {_q(c)}" for c in self.schema.names)
                + " WHERE false"
            )
        db.execute(f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS {body}")

        def drop() -> None:
            db.execute(f"DROP {kind} IF EXISTS {_q(name)}")

        return drop

    def to_arrow(self) -> pa.Table:
        return self.backend.arrow(self.view(), self.schema)

    def _values(self, columns: Sequence[str]) -> pa.Table:
        """Read from the parts as they lie, not added up: each row left is a row of a part."""
        schema = pa.schema([self.schema.field(c) for c in columns])
        if not self.parts:
            return schema.empty_table()
        return self.backend.arrow(self.backend.read(self.parts, schema), schema)

    def readable(self) -> bool:
        return all(os.path.isdir(p.path) for p in self.parts)


_NEGATIVE = "a bag of rows cannot hold a negative number of copies"


class Expanded(Native):
    """A state's rows, each as many times as its weight, where its parts hold
    a negative weight: computed when read, from the parts as they are then
    (ruling 459). Let K be the rows of the parts with a negative weight.
    Outside K every weight is positive, so the parts give the copies as they
    lie; the rows in K, few, are added up by the merge plan. A filter by key
    is linear, so the two are the sum's copies. A weight that adds up
    negative raises when the rows are read."""

    #: Its rows have no weight: nothing is left to add up.
    consolidated = True

    def __init__(self, state: PartsState, schema: pa.Schema):
        self.state, self.schema, self.backend = state, schema, state.backend
        self._frame: Any = None
        self._written: PartsState | None = None

    def retyped(self, schema: pa.Schema) -> Expanded:
        """These rows with the types of `schema`, which has the same columns."""
        return Expanded(self.state, schema)

    def raw(self) -> Any:
        return self.view()

    def written(self) -> PartsState:
        """The rows written once, as a part of their own."""
        if self._written is None:
            part = write_part(self.backend, self.view(), self.schema)
            self._written = PartsState((part,) if part.rows else (), self.schema, self.backend)
        return self._written

    def view(self, *_: Any) -> Any:
        """The rows as a frame."""
        if self._frame is None:
            z, b, names = self.state, self.backend, self.schema.names
            assert z.plan is not None, "parts that are not added up come with their plan"
            keys = b.read(z.negative_parts(), self.schema)
            raw = z.raw()
            with b.sized(z.parts):
                inside = b.arrow(
                    b.run(
                        z.plan,
                        z.schema,
                        b.filtered(raw, z.schema, names, keys, anti=False),
                        b.frame(z.schema.empty_table()),
                    ),
                    z.schema,
                    merged=True,
                )
            low = pc.call_function("min", [inside.column(WEIGHT)]).as_py()
            if low is not None and low < 0:
                raise ValueError(_NEGATIVE)
            rest = b.filtered(raw, z.schema, names, keys, anti=True)
            self._frame = b.union(b.copies(rest, names), b.copies(b.frame(inside), names))
        return self._frame

    def to_arrow(self) -> pa.Table:
        return self.backend.arrow(self.view(), self.schema)

    def _values(self, columns: Sequence[str]) -> pa.Table:
        return self.state._values(columns)

    def readable(self) -> bool:
        """Whether its parts can still be read here: a Spark state on an
        executor's disk is not, and DuckDB then does not attach it (#4321)."""
        return self.state.readable()

    def attach(
        self, db: duckdb.DuckDBPyConnection, name: str, *, table: bool = False
    ) -> Callable[[], None]:
        """A view in DuckDB that computes the rows from the parts' files, as
        `view` does, when it is read: nothing is read or written here. Rows are
        equal as the merge plan's equality has them: NULLs under `IS NOT
        DISTINCT FROM`, one zero and one NaN at DuckDB's joins and grouping,
        doubles inside lists and structs too (facts `duckdb-float-keys`,
        `duckdb-nan-equality`)."""
        kind = "TABLE" if table else "VIEW"
        names, w = [_q(c) for c in self.schema.names], _q(WEIGHT)

        def of(t: str) -> str:
            return ", ".join(f"{t}.{c}" for c in names)

        on = " AND ".join(f"p.{c} IS NOT DISTINCT FROM k.{c}" for c in names)
        copies = f"CASE WHEN {w} < 0 THEN error('{_NEGATIVE}') ELSE {w} END"
        z = self.state
        body = (
            f"WITH p AS (SELECT {of('t')}, t.{w} FROM {_read(z.parts)} t), "
            f"k AS (SELECT DISTINCT {of('t')} "
            f"FROM {_read(z.negative_parts())} t), "
            f"inside AS (SELECT {of('p')}, sum(p.{w}) AS {w} FROM p SEMI JOIN k ON {on} "
            "GROUP BY ALL), "
            f"weighted AS (SELECT {of('p')}, p.{w} FROM p ANTI JOIN k ON {on} UNION ALL "
            f"SELECT {of('inside')}, CAST({copies} AS BIGINT) FROM inside WHERE {w} <> 0) "
            f"SELECT {of('weighted')} FROM weighted, range(weighted.{w})"
        )
        db.execute(f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS {body}")

        def drop(held: PartsState = self.state) -> None:  # noqa: ARG001 - the parts live with the view
            db.execute(f"DROP {kind} IF EXISTS {_q(name)}")

        return drop


def _read(parts: Sequence[Part]) -> str:
    """DuckDB's `read_parquet` of the parts' Parquet files: a pattern for
    each part, with its directory's own `[`, `*` and `?` escaped (#4321).
    DuckDB raises where one matches no file. A folder `name=value` of the state's
    location is no partition: its value would hide the column of that name (#7123)."""
    globs = (os.path.join(glob.escape(p.path), "*.parquet") for p in parts)
    files = ", ".join("'" + g.replace("'", "''") + "'" for g in globs)
    return f"read_parquet([{files}], hive_partitioning = false)"


def _frame_of(z: Any, backend: Backend) -> Any:
    """A weighted table of any shape the store meets as a frame, its parts as
    they lie (not added up)."""
    if isinstance(z, PartsState):
        return z.raw()
    if isinstance(z, Lazy):
        return z.frame
    return backend.frame(z)


def _parts_of(z: Any, schema: pa.Schema, backend: Backend) -> tuple[Part, ...]:
    """The parts that make `z`: a state's own, a result or a change written
    as one (none for an empty table)."""
    if isinstance(z, PartsState):
        return z.parts
    if isinstance(z, pa.Table) and z.num_rows == 0:
        return ()
    return (write_part(backend, _frame_of(z, backend), schema),)


class PartsRows:
    """`Store`'s operations that match whole rows or keys, where the
    table is a state's parts: the engine filters the parts to the rows the
    small side names, and only those come back to the process, for the
    store's own operations on Arrow tables to finish (#3747). The parts are
    never read by the driver, so a state location only the executors reach
    serves too. A store mixes it in before those operations."""

    def _near(
        self, z: PartsState | Expanded, rows: pa.Table, cols: Sequence[str], *, added: bool = True
    ) -> pa.Table:
        """The rows of `z` whose `cols` equal those of some row of `rows`:
        the parts filtered as they lie, then, with `added`, the few rows
        found added up (a filter of the sum is the sum of the filters)."""
        b = z.backend
        if not rows.num_rows:
            return z.schema.empty_table()
        keys = b.frame(rows.select(list(cols)))
        near = b.arrow(b.filtered(z.raw(), z.schema, cols, keys, anti=False), z.schema)
        if added and not z.consolidated:
            return self.consolidated(near)  # type: ignore[attr-defined]
        return near

    @staticmethod
    def _row_columns(z: PartsState) -> list[str]:
        return [c for c in z.schema.names if c != WEIGHT]

    def matching(self, z: Any, rows: pa.Table) -> pa.Table:
        if not isinstance(z, PartsState):
            return super().matching(z, rows)  # type: ignore[misc]
        return self._near(z, rows, self._row_columns(z))

    def weights_in(self, z: Any, rows: pa.Table) -> pa.Array:
        if not isinstance(z, PartsState):
            return super().weights_in(z, rows)  # type: ignore[misc]
        near = self._near(z, rows, self._row_columns(z), added=False)  # weights_in adds them
        return super().weights_in(near, rows)  # type: ignore[misc]

    def missing(self, table: Any, change: pa.Table) -> pa.Table:
        if not isinstance(table, PartsState | Expanded):
            return super().missing(table, change)  # type: ignore[misc]
        deletes = change.filter(pc.call_function("less", [change.column(WEIGHT), 0]))
        cols = [c for c in change.schema.names if c != WEIGHT]
        return super().missing(self._near(table, deletes, cols), change)  # type: ignore[misc]

    def duplicate_keys(self, table: Any, cols: Sequence[str], among: pa.Table | None = None) -> int:
        if not isinstance(table, PartsState | Expanded):
            return super().duplicate_keys(table, cols, among)  # type: ignore[misc]
        if among is None:
            return table.backend.duplicates(table.view(), table.schema, cols, 0)[0]
        return super().duplicate_keys(self._near(table, among, cols), cols, among)  # type: ignore[misc]

    def duplicate_key_rows(
        self, table: Any, cols: Sequence[str], among: pa.Table | None, limit: int
    ) -> pa.Table:
        if not isinstance(table, PartsState | Expanded):
            return super().duplicate_key_rows(table, cols, among, limit)  # type: ignore[misc]
        if among is None:
            return table.backend.duplicates(table.view(), table.schema, cols, limit)[1]
        near = self._near(table, among, cols)
        return super().duplicate_key_rows(near, cols, among, limit)  # type: ignore[misc]

    def row_count(self, table: Any) -> int:
        if isinstance(table, Expanded):
            table = table.written()
        if not isinstance(table, PartsState):
            return super().row_count(table)  # type: ignore[misc]
        # Each part's footers count its rows; a weighted state is added up first.
        return sum(p.rows for p in table.consolidate().parts)


class PartsStore(Store[Any]):
    """A view's state as parts of Parquet files that the engine writes
    (`PartsState`). A weighted table that is an Arrow table (a change, the
    state per group) is handled in memory. An engine's store
    names its `Backend` in `default_backend`."""

    keep = True

    @abstractmethod
    def default_backend(self) -> Backend:
        """The engine's own backend, for a table that holds none."""

    def _backend_of(self, *handles: Any) -> Backend:
        """The backend of the first handle that has one, else the engine's."""
        for h in handles:
            if isinstance(h, PartsState | Lazy):
                return h.backend
        return self.default_backend()

    def merge(
        self, plan: str, schema: pa.Schema, a: State, b: State, *, keep: bool
    ) -> State | pa.Table:
        backend = self._backend_of(a, b)
        if keep:
            added = _parts_of(b, schema, backend)
            parts = tuple(p for p in (*_parts_of(a, schema, backend), *added) if p.rows)
            held = a if isinstance(a, PartsState) else None
            out = PartsState(
                parts,
                schema,
                backend,
                plan=plan,
                consolidated=held is not None and held.consolidated and parts == held.parts,
                base=held is not None and held.base and bool(parts) and parts[0] is held.parts[0],
            )
            # A table that is no state, merged alone, is added up now (a sealed input,
            # ruling 324 J1, #3757).
            fresh = held is None and not any(p.rows for p in added)
            return out.consolidate() if fresh or out.needs_compaction() else out
        frame = backend.run(plan, schema, _frame_of(a, backend), _frame_of(b, backend))
        return backend.arrow(frame, schema, merged=True)

    def kept(self, table: pa.Table) -> State:
        """`table` as one part, taken as added up already; a table that may
        repeat a row goes through a merge instead."""
        backend = self.default_backend()
        parts = tuple(p for p in _parts_of(table, table.schema, backend) if p.rows)
        return PartsState(parts, table.schema, backend, consolidated=True, base=bool(parts))

    def weighted(self, rows: Any, weight: int = 1) -> State:
        if not isinstance(rows, PartsState | Lazy):
            return super().weighted(rows, weight)
        out = weighted_schema(rows.schema)  # first: a frame would replace the user's column
        return Lazy(rows.backend.with_weight(rows.view(), weight), out, rows.backend)

    def negated(self, z: State) -> State:
        if not isinstance(z, PartsState | Lazy):
            return super().negated(z)
        return Lazy(z.backend.negate(_frame_of(z, z.backend)), z.schema, z.backend)

    def expanded(self, z: State) -> pa.Table | PartsState | Expanded:
        """Each row as many times as its weight (without `WEIGHT`). Where
        every weight is positive the parts alone give the copies, as parts of
        their own; otherwise the rows are computed when read (`Expanded`),
        and a negative weight is an error then."""
        if not isinstance(z, PartsState):
            return super().expanded(z)
        names = [c for c in z.schema.names if c != WEIGHT]
        schema = pa.schema([z.schema.field(c) for c in names])
        if not z.positive():
            return Expanded(z, schema)
        low, high = z.range()
        if not z.parts or (low == 1 and high == 1):
            return PartsState(z.parts, schema, z.backend)  # every row once: the parts' own files
        frame = z.backend.copies(z.raw(), names)
        return PartsState((write_part(z.backend, frame, schema),), schema, z.backend)

    def write_files(
        self, rows: State | pa.Table, schema: pa.Schema, directory: str
    ) -> list[str] | None:
        if not isinstance(rows, PartsState):
            return None
        out = self.expanded(rows)
        assert isinstance(out, PartsState | Expanded)
        return out.backend.write_files(out.view(), schema, directory)

    def has_negative(self, z: State) -> bool:
        if not isinstance(z, PartsState):
            return super().has_negative(z)
        if z.positive():
            return False  # weights of one sign add up to that sign
        if all(p.checked for p in z.negative_parts()):
            return False  # each was checked against every part before it
        low, _ = z.consolidate().range()
        return low is not None and low < 0

    def retire(self, view: Any, column: str, cutoff: Any) -> int:
        z = view.state
        if not isinstance(z, PartsState):
            return super().retire(view, column, cutoff)
        # Added up first: a row whose weights cancelled is not a bucket.
        gone, kept = z.backend.split(z.view(), column, cutoff)
        part = write_part(z.backend, kept, z.schema)
        view.state = PartsState(
            (part,), z.schema, z.backend, plan=z.plan, consolidated=True, base=bool(part.rows)
        )
        return gone

    def with_keys(self, z: State, columns: Sequence[str], keys: Any) -> State:
        if not isinstance(z, PartsState):
            return super().with_keys(z, columns, keys)
        return self._by_keys(z, columns, keys, anti=False)

    def without_keys(self, z: State, columns: Sequence[str], keys: Any) -> State:
        if not isinstance(z, PartsState):
            return super().without_keys(z, columns, keys)
        return self._by_keys(z, columns, keys, anti=True)

    def _by_keys(self, z: PartsState, columns: Sequence[str], keys: Any, *, anti: bool) -> State:
        # A filter by key is linear: it runs on the parts as they lie, and its
        # result is as added up as they are.
        b = z.backend
        out = b.filtered(z.raw(), z.schema, columns, _frame_of(keys, b), anti=anti)
        part = write_part(b, out, z.schema)
        return PartsState(
            (part,),
            z.schema,
            b,
            plan=z.plan,
            consolidated=z.consolidated,
            base=z.consolidated and bool(part.rows),
        )
