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


_DEFAULT: dict[str, Runtime[Any]] = {}

#: The store of the engine the running call runs on (`running_on`): a
#: refresh's, while the refresh reads its sources.
_RUNNING: ContextVar[Runtime[Any] | None] = ContextVar("sverify_running", default=None)


@contextlib.contextmanager
def running_on(store: Runtime[Any]) -> Iterator[None]:
    """Run the block on `store`: engine-less work in it, a source's change
    log grouped or its files read, takes `store` where it names none
    (`default_runtime`)."""
    token = _RUNNING.set(store)
    try:
        yield
    finally:
        _RUNNING.reset(token)


def default_runtime(own: Runtime[Any] | None = None) -> Runtime[Any]:
    """The runtime that does work no engine's data needs: grouping a source's
    change log, which every reader shares, or reading a table format's files
    (ruling 403, amendment E, E-2, as the ruling on engine-less work amends
    it). `own`, the store of the engine the call runs on, where the call runs
    on one (given, or set by `running_on`); else the default engine's
    (`sverify._engines.default`), one instance per process. The
    operations give equal Arrow tables on every store, so which one runs
    changes no result. A caller whose operation is
    optional on a store (`ibis`, `sink_writer`) asks the default engine's
    where `own` has none.

    Raises:
        ValueError: `own` is None and no engine that runs plans is the
            default (`sverify._engines.default`).
    """
    from sverify import _engines

    if own is None:
        own = _RUNNING.get()
    if own is not None:
        return own
    engine = _engines.default()
    if (runtime := _DEFAULT.get(engine)) is None:
        runtime = _DEFAULT[engine] = store_for(engine)
    return runtime
