"""Plugins installed for one test: sverify testing its own loader
(`sverify.profiles.plugins`) with records no package installs. A plugin's
own tests install its package instead (ruling 427)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from importlib.metadata import entry_points

import pytest

from sverify import profiles


class EntryPoint:
    """An entry point of `sverify.profiles` that loads `value`, or raises it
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
    (`profiles.installed`), as a notebook does. The rest test the entry-point
    loader itself, so they become entry points after sverify's own
    (`first=True`: before them): a record under another name, or an
    exception, which loading it raises."""
    with contextlib.ExitStack() as stack:

        def install(*records: tuple[str, object], first: bool = False) -> None:
            in_code = [
                v
                for name, v in records
                if not first and isinstance(v, profiles.ProfilePlugin) and v.engine == name
            ]
            added = [EntryPoint(n, v) for n, v in records if v not in in_code]
            if added:
                builtins = list(entry_points(group=profiles.GROUP))
                found = [*added, *builtins] if first else [*builtins, *added]
                monkeypatch.setattr(profiles, "entry_points", lambda group: found)
                profiles.plugins.cache_clear()
            if in_code:
                stack.enter_context(profiles.installed(*in_code))

        yield install
        # The entry points first, so leaving `installed` refreshes from the real ones.
        monkeypatch.undo()
    profiles.plugins.cache_clear()
