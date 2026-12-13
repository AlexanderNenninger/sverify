"""Plugins installed for one test: sverify testing its own loader
(`sverify.profiles.plugins`) with records no package installs. A plugin's
own tests install its package instead (ruling 427)."""

from __future__ import annotations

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
    """`install_plugins((name, record), ...)`: the installed entry points and
    these, after sverify's own (`first=True`: before them), until the test
    ends. A record may be an exception, which loading it raises."""

    def install(*records: tuple[str, object], first: bool = False) -> None:
        added = [EntryPoint(name, value) for name, value in records]
        builtins = list(entry_points(group=profiles.GROUP))
        found = [*added, *builtins] if first else [*builtins, *added]
        monkeypatch.setattr(profiles, "entry_points", lambda group: found)
        profiles.plugins.cache_clear()

    yield install
    profiles.plugins.cache_clear()
