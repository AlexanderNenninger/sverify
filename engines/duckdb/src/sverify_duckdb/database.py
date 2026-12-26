"""The process's DuckDB database (#173).

Internal: not part of sverify's public API.

One in-memory database serves every connection's Ibis backend, the DuckDB
engine and the weighted-table helpers, each through a cursor of its own: a
cursor's registered tables, temporary tables and settings are its own. A
database per connection would start a thread pool per connection, which
lives until the cyclic garbage collector frees the connection (its backend
refers back to it): a few hundred connections reach macOS's per-process
thread limit.

Tables DuckDB holds between calls (`Resident`, such as a view's
state) live in the database's main schema under names of their own, so every
cursor reads them. A resident's table is dropped once nothing refers to it:
the garbage collector queues it (`forget`), and the next cursor that asks
(`collect`) drops it, since a finalizer may run while a cursor is busy.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import threading
import uuid
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from sverify.engines import Native
from sverify.errors import MemoryLimitError

if TYPE_CHECKING:
    import duckdb

_DB: duckdb.DuckDBPyConnection | None = None
_LIMIT: str | None = None
"""The `SVERIFY_MEMORY_LIMIT` that `_DB` runs under."""
_LOCK = threading.RLock()
# Reentrant: `forget` runs from weakref finalizers, which the garbage
# collector may call inside `cursor` or `collect` while this thread holds
# the lock; a plain Lock deadlocks the process there.
_GONE: list[tuple[str, str]] = []


class _Owner:
    """One owner's cursor (`shared_cursor`), None until its first use, and
    the lock it is used under."""

    __slots__ = ("db", "lock")

    def __init__(self) -> None:
        self.db: duckdb.DuckDBPyConnection | None = None
        self.lock = threading.Lock()


_OWNERS: dict[str, _Owner] = {}


def module() -> Any:
    """The `duckdb` module, or an `ImportError` that names the extra: verifying
    needs no DuckDB, and what runs on it does (#1288)."""
    try:
        import duckdb
    except ImportError as e:
        raise ImportError("this needs DuckDB: pip install 'sverify[duckdb]'") from e
    return duckdb


class _Lazy:
    """The `duckdb` module, imported on first use: a module that names DuckDB
    in its code imports without it, and fails with `module`'s message where it
    runs."""

    def __getattr__(self, name: str) -> Any:
        return getattr(module(), name)


lazy: Any = _Lazy()


def _limit() -> str:
    return os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip()


def limits() -> dict[str, bool | float | int | list[str] | str]:
    """The settings `SVERIFY_MEMORY_LIMIT` asks of the database (#744,
    #783): DuckDB's `memory_limit` (`"2GB"`, `"512MB"`), and a directory to
    spill to beyond it (DuckDB's `temp_directory`), `SVERIFY_TEMP_DIRECTORY`
    or one under the system's temporary directory. Empty when the variable
    is unset or empty."""
    if not (limit := _limit()):
        return {}
    spill = os.environ.get("SVERIFY_TEMP_DIRECTORY") or _spill_directory()
    return {"memory_limit": limit, "temp_directory": spill}


_SPILL: tuple[int, str] | None = None


def _spill_directory() -> str:
    """This process's own directory under the system's temporary one, made
    once and removed at exit; a forked child makes its own. `mkdtemp` makes it
    for this user alone, under a name nobody else can make first (#3709)."""
    global _SPILL
    with _LOCK:
        if _SPILL is None or _SPILL[0] != os.getpid():
            path = tempfile.mkdtemp(prefix="sverify-spill-")
            atexit.register(_remove, os.getpid(), path)
            _SPILL = (os.getpid(), path)
        return _SPILL[1]


def _remove(pid: int, path: str) -> None:
    """Remove `path` in the process `pid` only: a forked child inherits its
    parent's exit handlers, and the directory is the parent's."""
    if os.getpid() == pid:
        shutil.rmtree(path, ignore_errors=True)


def _out_of_memory(e: BaseException) -> bool:
    """Whether `e`, or an exception it was raised from, is DuckDB running
    out of its `memory_limit`."""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if type(cur).__name__ == "OutOfMemoryException" or "Out of Memory Error" in str(cur):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def memory_limit_error(e: BaseException, stage: str, db: Any = None) -> MemoryLimitError | None:
    """`e` as a `MemoryLimitError` where it is DuckDB out of memory, with the
    limit the database `db` reports (the process's database by default);
    None for any other error."""
    if isinstance(e, MemoryLimitError) or not _out_of_memory(e):
        return None
    limit = "DuckDB's default"
    try:
        db = db if db is not None else _DB
        if db is not None:
            row = db.execute("SELECT current_setting('memory_limit')").fetchone()
            limit = str(row[0]) if row else limit
    except Exception:  # noqa: BLE001 - the limit only names itself in the message
        pass
    what = "refreshing" if stage == "refresh" else "running the plan"
    error = MemoryLimitError(
        f"DuckDB ran out of its memory limit ({limit}) while {what}"
        + ("; nothing was committed" if stage == "refresh" else "")
        + ": raise it with SVERIFY_MEMORY_LIMIT or --memory-limit (such as 4GB), "
        "or give the run less data",
        stage=stage,
        limit=limit,
        setting="SVERIFY_MEMORY_LIMIT",
    )
    for note in getattr(e, "__notes__", ()):
        error.add_note(note)
    return error


def cursor() -> duckdb.DuckDBPyConnection:
    """A new connection to the process's database, under `limits`, at the
    time zone UTC: an instant (a UTC-zoned timestamp, #1725) then comes back
    to Arrow zoned UTC as it went in, and not in the host's zone, which the
    plans sverify writes refuse. The values are the same; no plan reads the
    zone (`sverify_duckdb`)."""
    global _DB, _LIMIT
    with _LOCK:
        if _DB is None:
            _DB, _LIMIT = module().connect(config=limits()), _limit()
        _apply_limits()
        c = _DB.cursor()
    c.execute("SET TimeZone = 'UTC'")
    return c


def _apply_limits() -> None:
    """Set `limits` on the process's database where `SVERIFY_MEMORY_LIMIT` has
    changed since it opened, or since the last call; with none, back to DuckDB's
    own `memory_limit`. Every cursor sverify takes asks, so the core only sets
    the variable. DuckDB keeps a temporary directory it has spilled to."""
    global _LIMIT
    if _DB is None or _limit() == _LIMIT:
        return
    with _LOCK:
        if not (now := limits()):
            _DB.execute("RESET memory_limit")
        for name, value in now.items():
            try:
                _DB.execute(f"SET {name} = '{value}'")
            except module().NotImplementedException:
                if name != "temp_directory":  # which cannot change once used
                    raise
        _LIMIT = _limit()


@contextmanager
def shared_cursor(owner: str, *, sweep: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    """`owner`'s cursor of the process's database, used under `owner`'s lock
    for the length of the `with` block: made at the first use, kept across
    calls (a cursor costs a connection's setup) and dropped by `reset`, and by
    a block that ends with an exception (it may have left a temporary name). Each
    owner has a cursor of its own, so one owner's calls never wait on
    another's. With `sweep`, the residents nothing refers to any more are
    dropped first (`collect`)."""
    own = _OWNERS.get(owner)
    if own is None:
        with _LOCK:
            own = _OWNERS.setdefault(owner, _Owner())
    with own.lock:
        db = own.db
        if db is None:
            db = own.db = cursor()
        else:
            _apply_limits()
        try:
            if sweep:
                collect(db)
            yield db
        except BaseException:
            # An interrupt may land between a block's `CREATE VIEW` and the
            # clean-up it registers after it, leaving a temporary name on the
            # cursor that every later call would meet (#6114). The owner's
            # lock is held, so no other thread uses the cursor: give it up,
            # and the next call makes a new one, without the names.
            own.db = None
            with suppress(Exception):
                db.close()
            raise


def fetched(db: duckdb.DuckDBPyConnection, sql: str) -> list[tuple]:
    """The rows of `sql` on a connection that lives on, such as the one a job's
    tables are on. An interrupt before `fetchall` leaves the result open, and
    DuckDB then refuses every `register` on the connection (#6151)."""
    try:
        return db.execute(sql).fetchall()
    except BaseException:
        db.abort()
        raise


def reset() -> None:
    """Close the process's database; the next `cursor` opens a new one. For
    the sqllogictest replay (`sverify_dev.slt`): a DuckDB `FATAL` error
    invalidates a database for good, and every later query on it fails."""
    global _DB
    with _LOCK:
        for own in _OWNERS.values():
            own.db = None
        if _DB is not None:
            _DB.close()
        _DB = None
        _GONE.clear()


def forget(name: str, kind: str) -> None:
    """Queue resident `name` (a `TABLE` or `VIEW`) to be dropped."""
    with _LOCK:
        _GONE.append((name, kind))


def collect(db: duckdb.DuckDBPyConnection) -> None:
    """Drop the residents nothing refers to any more, through `db`."""
    with _LOCK:
        gone = _GONE[:]
        # Keep what a finalizer queued since the copy.
        del _GONE[: len(gone)]
    # Views first: one may read a table dropped in the same batch.
    for name, kind in sorted(gone, key=lambda g: g[1] != "VIEW"):
        db.execute(f'DROP {kind} IF EXISTS main."{name}"')


#: In a forked child, the parent's database and cursors it gave up, kept so
#: that nothing finalizes them.
_INHERITED: list[Any] = []


def _forked() -> None:
    """In a forked child, whose locks another thread of the parent may have
    held: a fork copies the lock and not the thread, so each starts over. A
    database some thread was using at the fork may hold DuckDB's own locks
    too, so the child then opens a new one, without the parent's residents."""
    global _DB, _LOCK
    # Taken: by a thread that is gone here (the forking thread could take its own again).
    busy = not _LOCK.acquire(blocking=False)
    if not busy:
        _LOCK.release()
    _LOCK = threading.RLock()
    for own in _OWNERS.values():
        busy = busy or own.lock.locked()
        own.lock = threading.Lock()
    if busy:
        _INHERITED.extend([_DB, *(own.db for own in _OWNERS.values())])
        for own in _OWNERS.values():
            own.db = None
        _DB = None
        _GONE.clear()


if hasattr(os, "register_at_fork"):  # not on Windows
    os.register_at_fork(after_in_child=_forked)


def _q(name: str) -> str:
    """A quoted DuckDB identifier."""
    return '"' + name.replace('"', '""') + '"'


class Resident(Native):
    """A table DuckDB holds between calls, in the main schema of the
    process's database, such as a view's state. An
    operation on it makes a new one, except that a refresh updates a view's
    state in place (`DuckDBStore.apply`). Its table is dropped
    once nothing refers to the `Resident`.

    Attributes:
        name: The table's (or view's) name in the main schema.
        schema: Its schema, as DuckDB gives it to Arrow.
        kind: `"TABLE"`, or `"VIEW"` for a view of other residents, which
            it keeps alive (`reads`).
    """

    def __init__(
        self,
        name: str,
        schema: pa.Schema,
        kind: str = "TABLE",
        reads: tuple[Resident, ...] = (),
    ):
        self.name, self.schema, self.kind, self.reads = name, schema, kind, reads
        weakref.finalize(self, forget, name, kind)

    @staticmethod
    def new_name() -> str:
        return f"__sverify_resident_{uuid.uuid4().hex}"

    @property
    def ref(self) -> str:
        """The table's qualified name, for SQL."""
        return f'main."{self.name}"'

    def attach(
        self, db: duckdb.DuckDBPyConnection, name: str, *, table: bool = False
    ) -> Callable[[], None]:
        kind = "TABLE" if table else "VIEW"
        db.execute(f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS SELECT * FROM {self.ref}")

        def drop() -> None:
            db.execute(f"DROP {kind} IF EXISTS {_q(name)}")

        return drop

    def to_arrow(self) -> pa.Table:
        db = cursor()
        try:
            return db.sql(f"SELECT * FROM {self.ref}").to_arrow_table().cast(self.schema)
        finally:
            db.close()

    def __repr__(self) -> str:
        return f"Resident({self.name!r}, {self.kind})"
