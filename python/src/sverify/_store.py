"""The state store: the contract an engine meets to run incremental pipelines
(#1189).

Internal: not part of sverify's public API. An engine's plugin names its
store (`EnginePlugin.store`, a `sverify.engines.Store`), and `store_for`
makes one. sverify holds no state
of its own and picks no store. `sverify._state` adds up states (`Merger`).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sverify._plugins import Store
    from sverify._unsupported import MemoryLimitError

type State = Any
"""A weighted table as the engine holds it: its store's handle (`Store`'s
`S`), opaque to sverify, which passes it between the engine's store and its
runner."""


def store_for(engine: object) -> Store[Any]:
    """The store of the engine a view's plans run on: an instance of its
    plugin's `Store`.

    Raises:
        EngineMissingError: The engine's package is not installed.
        ValueError: The engine's plugin has no store, so it keeps no
            pipeline state.
    """
    from sverify import _plugins

    plugin = _plugins.need(engine)
    name = plugin.engine if plugin is not None else engine
    if plugin is None or plugin.store is None:
        stores = sorted(e for e, p in _plugins.plugins().items() if p.store)
        raise ValueError(
            f"{name!r} keeps no pipeline state (its plugin has no EnginePlugin.store), "
            "so it refreshes no node: refresh on an engine with one"
            + (f" ({', '.join(map(repr, stores))})" if stores else "")
        )
    return plugin.store()


#: The stores engine-less work shares, one per store class (`_shared`).
_SHARED: dict[type[Store[Any]], Store[Any]] = {}

#: The engine the running call runs on (`running_on`): a refresh's or a
#: pipeline's.
_RUNNING: ContextVar[object | None] = ContextVar("sverify_running", default=None)


@contextlib.contextmanager
def running_on(engine: object) -> Iterator[None]:
    """Run the block on `engine` (ruling 514, R1): engine-less work in it, a
    source's change log grouped or its files read, is done by its store where
    the work names none (`engineless`). The public source protocol
    (`latest()`, `changes(since, until)`) takes no engine, so the block
    carries it.

    Only work that takes Arrow and gives Arrow reads it. Pipeline code on
    data its engine may hold as a handle passes its store explicitly
    (ruling 403, E-1). A thread started inside the block sees none of it
    unless it copies the context (`contextvars.copy_context`); there the
    work refuses as outside a refresh, and gives no other result."""
    token = _RUNNING.set(engine)
    try:
        yield
    finally:
        _RUNNING.reset(token)


def _shared(engine: object) -> Store[Any] | None:
    """The store of `engine` (a name or a session) that engine-less work
    shares, one per process; None where the engine keeps no state."""
    from sverify import _plugins

    plugin = _plugins.find(engine)
    return None if plugin is None or plugin.store is None else _one(plugin.store)


def _one(kind: type[Store[Any]]) -> Store[Any]:
    """The process's one store of the class `kind`."""
    if (store := _SHARED.get(kind)) is None:
        store = _SHARED[kind] = kind()
    return store


def engineless() -> tuple[object, Store[Any]]:
    """The engine whose store does work that belongs to no engine, and that
    store: grouping a source's change log, which every reader shares, or
    reading a table format's files (ruling 403, amendment E, E-2, as ruling
    514 amends it). The engine the call runs on (`running_on`) where it
    keeps state, else the default engine (`sverify._engines.default`). The
    operations give equal Arrow tables on every store, so which one runs
    changes no result.

    Raises:
        ValueError: The call runs on no engine with a store, and several
            engines run plans here with none the default.
        EngineMissingError: No engine that runs plans is installed, or the
            one `SVERIFY_ENGINE` names is not.
    """
    from sverify import _engines

    if (engine := _RUNNING.get()) is not None and (store := _shared(engine)) is not None:
        return engine, store
    engine = _engines.default()
    return engine, _shared(engine) or store_for(engine)  # which refuses, naming the engines


def default_store(own: Store[Any] | None = None) -> Store[Any]:
    """The store that does engine-less work: `own`, the caller's store, or
    else `engineless`'s. For an operation every store has; `optional` asks
    for one that a store may lack."""
    return engineless()[1] if own is None else own


def optional[T](ask: Callable[[Store[Any]], T | None], own: Store[Any] | None) -> T | None:
    """What `ask` gets of `own`, the store of the engine the call runs on, or
    else of the default engine's store: an operation a store may lack
    (`Store.ibis`, `Store.sink_writer`; ruling 514, R1). None where
    neither has it, also where no engine is the default or the one
    `SVERIFY_ENGINE` names is not installed: the call names its own."""
    from sverify import _engines
    from sverify._unsupported import EngineMissingError

    if own is not None and (found := ask(own)) is not None:
        return found
    try:
        default = _shared(_engines.default())
    except (ValueError, EngineMissingError):
        return None
    return None if default is None else ask(default)


def sql_store() -> Store[Any]:
    """The store of the engine that reads SQL text (`_plugins.SQL_DIALECT`),
    shared by the process. It runs a source's `where`, which is that SQL, and
    computes the digest of a source's rows. A source belongs to no engine, and
    several nodes may read one, so neither depends on the engine a node runs on
    or on the default engine, which there may be none of.

    Raises:
        EngineMissingError: The engine is not installed; the message names its
            extra.
    """
    from sverify import _plugins

    plugin, _ = _plugins.sql_front_end(_plugins.SQL_DIALECT)
    return _shared(plugin.engine) or store_for(plugin.engine)


def memory_limit_error(e: BaseException, stage: str, engine: object) -> MemoryLimitError | None:
    """`e` as a `MemoryLimitError` where the store of `engine`, the one the run
    or refresh is on, or `sql_store` says it is one."""
    from sverify._unsupported import EngineMissingError, MemoryLimitError

    if isinstance(e, MemoryLimitError):
        return None
    try:
        own = _shared(engine)
        if own is not None and (found := own.memory_limit_error(e, stage)) is not None:
            return found
        return sql_store().memory_limit_error(e, stage)
    except (ValueError, EngineMissingError):
        return None


def held(table: object) -> bool:
    """Whether an installed engine's store holds `table` itself (`Store.in_place`).

    It reads the records and looks no engine up by name, which would refuse one
    whose record or manifest is wrong: a run on DuckDB doesn't need that one."""
    from sverify import _plugins
    from sverify._plugins import Store

    kinds = [p.store for p in _plugins.plugins().values() if p.store is not None]
    return any(_one(k).in_place(table) for k in kinds if k.in_place is not Store.in_place)


def holds_tables(engine: object) -> Any:
    """The engine whose connection holds the Arrow tables of a run on `engine`
    (a name or a session), for `sverify.engine.connect`: `engine` itself where
    it runs plans here, else the one its store keeps a connection's Ibis tables
    in (Spark's keeps them in DuckDB). None, so the default engine, only
    where its store names none: the call named its engine (ruling 514, R1)."""
    from sverify import _engines, _plugins

    plugin = _plugins.need(engine)
    if plugin is None:
        return None
    if plugin.engine in _engines.LOCAL:
        return plugin.engine
    store = _shared(engine)
    tables = None if store is None else store.ibis()
    return tables.name if tables is not None and tables.name in _engines.LOCAL else None
