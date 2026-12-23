"""The default engine of the test suite: DuckDB, for a call a test makes
without naming an engine, and for nothing else.

The CI environment has DuckDB and Polars, where a call that names no engine
refuses (#5003). Setting `SVERIFY_ENGINE` for the suite answered every such
call, and also sverify's own requests for a default inside a call that did
name its engine: it hid four bugs that a user with two engines would have
met. So `sverify._engines.default` is replaced for the run. It gives DuckDB
where the outermost sverify function on the stack, the one the test called,
was given no engine, and otherwise what a user without the variable gets.

A test that sets the variable itself (`monkeypatch.setenv`) gets sverify's own
`default`, and one about the refusal calls `as_a_user`. A Python a test starts
has no default: name an engine there, or give it `SVERIFY_ENGINE`.
"""

from __future__ import annotations

import os
import sys
import sysconfig
from importlib.util import find_spec
from pathlib import Path
from types import FrameType

import pytest

#: The functions that take no engine and do work that belongs to none: where
#: several engines are installed and none is the default, they refuse a user
#: (ruling 514, R5). A test calls them by hand, as its setup or its subject.
#: Add one only if a user's call of it should refuse too.
ENGINELESS = frozenset(
    {
        "StaticSource.apply",
        "Scan.to_arrow",
        "Source.latest",
        "Source.snapshot",
        "IcebergSource.changes",
        "IcebergSource.snapshot",
        "snapshot_diff",
        "_apply_change",
        "default_runtime",
    }
)

_LIBRARIES = tuple({sysconfig.get_path(p) for p in ("stdlib", "purelib", "platlib")})


def _called_by_the_test(root: str) -> FrameType | None:
    """The outermost frame of sverify's that the test's code called: frames of
    libraries between two of sverify's (Ibis calling back) don't end it."""
    frame: FrameType | None = sys._getframe(2)
    outermost = None
    while frame is not None:
        file = frame.f_code.co_filename
        if file.startswith(root):
            outermost = frame
        elif outermost is not None and not file.startswith((*_LIBRARIES, "<")):
            break
        frame = frame.f_back
    return outermost


def _names_no_engine(frame: FrameType) -> bool:
    """Whether the call `frame` runs was given no engine or dialect, by a
    parameter of that name, or is of a function that takes none by nature
    (`ENGINELESS`). A local variable of that name says nothing."""
    code, given = frame.f_code, frame.f_locals
    parameters = code.co_varnames[: code.co_argcount + code.co_kwonlyargcount]
    return (
        code.co_qualname in ENGINELESS
        or any(name in parameters and given.get(name) is None for name in ("engine", "dialect"))
        or getattr(given.get("args"), "engine", "") is None  # the CLI's parsed arguments
    )


def install() -> None:
    """Replace `sverify._engines.default` for this process, where DuckDB is
    installed and the environment names no engine."""
    if os.environ.get("SVERIFY_ENGINE") or find_spec("duckdb") is None:
        return
    if find_spec("sverify_duckdb") is None:
        return
    import sverify
    from sverify import _engines

    root, own = str(Path(sverify.__file__).parent) + os.sep, _engines.default

    def default() -> str:
        if not os.environ.get(_engines.ENGINE_VARIABLE):
            called = _called_by_the_test(root)
            if called is not None and _names_no_engine(called):
                return "duckdb"
        return own()

    default.__doc__ = own.__doc__
    default.own = own  # type: ignore[attr-defined] - for `as_a_user`
    _engines.default = default


def as_a_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """For the rest of the test, `default` is sverify's own and the variable
    is unset: what a user who names no engine gets."""
    from sverify import _engines

    monkeypatch.delenv(_engines.ENGINE_VARIABLE, raising=False)
    monkeypatch.setattr(_engines, "default", getattr(_engines.default, "own", _engines.default))
