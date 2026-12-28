"""The engine settings each profile assumes, checked before a routed run
(#444, alongside D14's version check in `sverify.routes`).

Internal: not part of sverify's public API.

A profile's facts were probed under the engine's default settings
(`engines/<engine>/facts/`, each fact's `settings`). A session
that changes one of them changes what the engine computes, so a routed run
reads the settings the plan will run under and compares them with the
profile's: a setting a choice-table row depends on refuses the run, one
that only changes behaviour sverify does not rely on warns.

The checker states each engine's settings (`_checker.engine_entry`); its plugin
(`sverify.engines.Runner`) reads them and says how to put one back.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from typing import Any

from sverify import _checker, _plugins
from sverify._plugins import Setting


def settings_of(engine: str) -> tuple[Setting, ...]:
    """The settings `engine`'s profile assumes, as the checker states them;
    `()` for an engine without a profile.

    Raises:
        EngineMissingError: The engine's package is not installed, or the
            checker in use doesn't know the profile the package names.
    """
    p = _plugins.need(engine)
    return () if p is None else _checker.engine_entry(p).settings


def _norm(v: Any) -> Any:
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ("true", "false"):
            return low == "true"
        return low
    return v


_READ: ContextVar[dict[tuple[str, int], dict[str, Any]] | None] = ContextVar(
    "sverify_engine_settings_read", default=None
)


@contextlib.contextmanager
def read_once() -> Iterator[None]:
    """Within the block, `current` reads each engine's settings once: a
    refresh checks every report of every stage against the same settings
    (`sverify.nodes._routes`)."""
    token = _READ.set({})
    try:
        yield
    finally:
        _READ.reset(token)


def current(engine: str, session: Any = None) -> dict[str, Any]:
    """The settings of `engine` that its profile assumes, as a run will see
    them (in `session`, an engine session the caller passes; None: the one
    the next run uses); empty for an engine without a profile, one whose
    plugin reads its settings where it runs, and Spark before sverify's
    session starts (it starts with `SPARK_CONF`)."""
    if (read := _READ.get()) is None:
        return _current(engine, session)
    key = (engine, id(session))
    if key not in read:
        read[key] = _current(engine, session)
    return dict(read[key])


def _current(engine: str, session: Any) -> dict[str, Any]:
    p = _plugins.find(engine)
    settings = settings_of(engine)
    read = p.runner.read_settings if p is not None and p.runner else None
    if not settings or read is None:
        return {}
    return dict(read([s.name for s in settings], session))


def differences(engine: str, values: Mapping[str, Any] | None = None) -> list[tuple[Setting, Any]]:
    """The settings of `engine` (read now, or `values`) that differ from its
    profile's, with the value found."""
    found = current(engine) if values is None else values
    return [
        (s, found[s.name])
        for s in settings_of(engine)
        if s.name in found and _norm(found[s.name]) not in s.expected
    ]


def relies(setting: Setting, depends: list[dict] | None) -> bool:
    """Whether a plan that depends on `depends` (None: unknown) relies on
    `setting`."""
    if not setting.options or depends is None:
        return True
    return any(d["option"] in setting.options and not d.get("stated") for d in depends)


def restore(engine: str, setting: Setting) -> str:
    """How the user puts a setting back."""
    p = _plugins.find(engine)
    if p is not None and p.runner is not None and p.runner.restore is not None:
        return p.runner.restore(setting)
    return f"set {setting.name} back to {setting.expected[0]!r}"


def describe(engine: str, setting: Setting, value: Any) -> str:
    """How a check names a setting that differs."""
    want = " or ".join(repr(v) for v in setting.expected)
    return (
        f"{engine}'s {setting.name} is {value!r}, and the facts of "
        f'semantics="{engine}" hold under {want} (the facts in '
        f"engines/{engine}/facts that name {setting.name}): it changes {setting.affects}"
    )
