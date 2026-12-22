"""The state store: the contract an engine meets to run incremental pipelines
(#1189).

Internal: not part of sverify's public API. An engine's plugin names its
runtime (`ProfilePlugin.runtime`, a `sverify.profiles.Runtime`), whose
instances are its stores; `store_for` makes one. sverify holds no state
of its own and picks no store. `sverify._state` adds up states (`Merger`).
"""

from __future__ import annotations

import contextlib
import inspect
from collections.abc import Iterator
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sverify.profiles import Runtime

type State = Any
"""A weighted table as the engine holds it: its store's handle (`Runtime`'s
`S`), opaque to sverify, which passes it between the engine's store and its
runner."""


def _keeps_state(runtime: type[Runtime[Any]] | None) -> bool:
    """A runtime class that keeps a pipeline's state: one that implements
    every operation on it, those that group rows included (ruling 403,
    amendment C). A runtime that only runs plans leaves them abstract."""
    return runtime is not None and not inspect.isabstract(runtime)


def store_for(engine: object) -> Runtime[Any]:
    """The store of the engine a view's plans run on: an instance of its
    plugin's `Runtime`.

    Raises:
        ValueError: The engine's plugin has no runtime, so it keeps no
            pipeline state.
    """
    from sverify import profiles

    plugin = profiles.find(engine)
    name = plugin.engine if plugin is not None else engine
    if plugin is None or plugin.runtime is None or not _keeps_state(plugin.runtime):
        runtimes = sorted(e for e, p in profiles.plugins().items() if _keeps_state(p.runtime))
        raise ValueError(
            f"{name!r} keeps no pipeline state (its plugin has no ProfilePlugin.runtime, "
            "or one without the operations that group rows), "
            "so it refreshes no node: refresh on an engine with one"
            + (f" ({', '.join(map(repr, runtimes))})" if runtimes else "")
        )
    return plugin.runtime()


_SHARED: dict[str, Runtime[Any]] = {}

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
    data its engine may hold as a handle passes its runtime explicitly
    (ruling 403, E-1). A thread started inside the block sees none of it
    unless it copies the context (`contextvars.copy_context`); there the
    work refuses as outside a refresh, and gives no other result."""
    token = _RUNNING.set(engine)
    try:
        yield
    finally:
        _RUNNING.reset(token)


def _shared(engine: object) -> Runtime[Any]:
    """The store of `engine` that engine-less work shares, one per process."""
    if not isinstance(engine, str):  # a session, whose store is its own
        return store_for(engine)
    if (runtime := _SHARED.get(engine)) is None:
        runtime = _SHARED[engine] = store_for(engine)
    return runtime


def engineless() -> tuple[object, Runtime[Any]]:
    """The engine whose store does work that belongs to no engine, and that
    store: grouping a source's change log, which every reader shares, or
    reading a table format's files (ruling 403, amendment E, E-2, as ruling
    514 amends it). The engine the call runs on (`running_on`) where it
    keeps state, else the default engine (`sverify._engines.default`). The
    operations give equal Arrow tables on every store, so which one runs
    changes no result.

    Raises:
        ValueError: The call runs on no engine with a store, and no engine
            that runs plans is the default.
        EngineMissingError: Nor is the engine `SVERIFY_ENGINE` names
            installed.
    """
    from sverify import _engines

    if (engine := _RUNNING.get()) is not None:
        with contextlib.suppress(ValueError):  # it keeps no state
            return engine, _shared(engine)
    engine = _engines.default()
    return engine, _shared(engine)


def default_runtime(own: Runtime[Any] | None = None) -> Runtime[Any]:
    """The runtime that does engine-less work: `own`, the caller's store,
    or else `engineless`'s. A caller whose operation is optional on a store
    (`ibis`, `sink_writer`) asks again without `own` where `own` has none."""
    return engineless()[1] if own is None else own
