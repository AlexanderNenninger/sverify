"""The environment variables a proof reads, and a way to read other values for one
proof without touching `os.environ` (#5515).

A report runs its hints' proofs when a hint is first read, with the checker, cache
and memory cap that `verify` had. A context variable holds those values for the
thread that runs them, so another thread's proofs, which read the process's
environment, are not affected.
"""

import contextlib
import contextvars
import os
from collections.abc import Iterator, Mapping

#: The variables a proof reads: the checker and the proof cache.
NAMES = (
    "SVERIFY_CHECKER",
    "SVERIFY_CHECKER_MEMORY_MB",
    "SVERIFY_CACHE",
    "SVERIFY_CACHE_DIR",
    "XDG_CACHE_HOME",
)

_held: contextvars.ContextVar[Mapping[str, str | None] | None] = contextvars.ContextVar(
    "sverify_proof_env", default=None
)


def snapshot() -> dict[str, str | None]:
    """The variables a proof reads, as they are now."""
    return {k: getenv(k) for k in NAMES}


def getenv(name: str) -> str | None:
    """`os.environ.get`, or the value `using` holds for this context."""
    held = _held.get()
    value = os.environ.get(name) if held is None or name not in held else held[name]
    return value


@contextlib.contextmanager
def using(env: Mapping[str, str | None]) -> Iterator[None]:
    """Proofs run in this block read `env` instead of the environment."""
    token = _held.set(env)
    try:
        yield
    finally:
        _held.reset(token)
