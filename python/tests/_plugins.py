"""Plugins installed for one test: sverify testing its own loader
(`sverify.engines.plugins`) with records no package installs. A plugin's
own tests install its package instead (ruling 427)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from importlib.metadata import entry_points
from typing import Any

import pytest

from sverify import _checker, _plugins


class EntryPoint:
    """An entry point of `sverify.engines` that loads `value`, or raises it
    where it is an exception."""

    def __init__(self, name: str, value: object) -> None:
        self.name = name
        self._value = value

    def load(self) -> object:
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


@pytest.fixture
def install_plugins(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """`install_plugins((name, record), ...)`: these records installed until
    the test ends. A record under its own engine's name is registered in code
    (`sverify.engines.installed`), as a notebook does. The rest test the entry-point
    loader itself, so they become entry points after sverify's own
    (`first=True`: before them): a record under another name, or an
    exception, which loading it raises."""
    with contextlib.ExitStack() as stack:

        def install(*records: tuple[str, object], first: bool = False) -> None:
            in_code = [
                v
                for name, v in records
                if not first and isinstance(v, _plugins.EnginePlugin) and v.engine == name
            ]
            added = [EntryPoint(n, v) for n, v in records if v not in in_code]
            if added:
                builtins = list(entry_points(group=_plugins.GROUP))
                found = [*added, *builtins] if first else [*builtins, *added]
                monkeypatch.setattr(
                    _plugins, "entry_points", lambda group: found if group == _plugins.GROUP else []
                )
                _plugins.plugins.cache_clear()
            if in_code:
                stack.enter_context(_plugins.installed(*in_code))

        yield install
        # The entry points first, so leaving `installed` refreshes from the real ones.
        monkeypatch.undo()
    _plugins.plugins.cache_clear()


@pytest.fixture
def state_engine(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """`state_engine(engine, **fields)`: what a checker states of `engine`
    (`_checker.EngineEntry`) until the test ends, for a record whose checker
    no test builds."""
    stated: dict[str, _checker.EngineEntry] = {}
    asked, knows = _checker.engine_entry, _checker._knows
    monkeypatch.setattr(_checker, "engine_entry", lambda p: stated.get(p.engine) or asked(p))
    monkeypatch.setattr(_checker, "_knows", lambda e: e in stated or knows(e))

    def state(engine: str, **fields: Any) -> None:
        stated[engine] = _checker.EngineEntry(**fields)

    return state
