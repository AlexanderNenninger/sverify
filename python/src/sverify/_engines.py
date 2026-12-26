"""The engines sverify names, from the installed plugins (#1166, #1189).

Internal: not part of sverify's public API. Every engine, sverify's own
among them, is an `EnginePlugin` registered under `sverify.engines`
(`sverify._builtin`); the sets the rest of sverify reads are derived from
them here, on their first use. Which engines have a profile of
their own is the checker's (`substrait-check --options`, `"profiles"`);
`tests/test_engines_table.py` checks the types that name them (`Engine`,
`Semantics`) against it.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from typing import Any

from sverify._plugins import _ON_CHANGE, SQL_DIALECT, plugins

# Re-exported: the errors for an engine that is not installed live beside the registry.
from sverify._plugins import _engine_extras as _engine_extras
from sverify._plugins import not_installed as not_installed
from sverify._unsupported import EngineMissingError

#: The engines a `Connection` runs plans on (`sverify.engines.ENGINES`).
LOCAL: tuple[str, ...]
#: The engines sverify supports, local or not: every plugin that runs plans
#: or writes their SQL (a profile alone, Substrait's, is no engine).
SUPPORTED: tuple[str, ...]
#: The dialects `to_sql` writes.
DIALECTS: tuple[str, ...]
#: Every engine sverify names: each plugin's.
NAMED: frozenset[str]
#: The modules each engine needs.
MODULES: Mapping[str, tuple[str, ...]]
#: The engines whose plans read the context source (`Profile.context_fact`).
CONTEXT: frozenset[str]
#: The Ibis backends of those engines, by the engine's name or a module it
#: runs on (Spark's `pyspark`).
CONTEXT_BACKENDS: frozenset[str]
#: The engines whose Ibis backend gives each `now()` its own value, by the
#: engine's name or a module it runs on, with the fact that says so
#: (`Profile.context_refused`).
CONTEXT_REFUSED: Mapping[str, str]


def _derived() -> dict[str, Any]:
    """The sets above, from the registry."""
    found = plugins()
    modules = {e: p.runner.modules if p.runner else () for e, p in found.items()}
    context = frozenset(e for e, p in found.items() if p.profile and p.profile.context_fact)
    return {
        "LOCAL": tuple(e for e, p in found.items() if p.runner and p.runner.local),
        "SUPPORTED": tuple(e for e, p in found.items() if p.runner or p.dialect),
        "DIALECTS": tuple(e for e, p in found.items() if p.dialect),
        "NAMED": frozenset(found),
        "MODULES": modules,
        "CONTEXT": context,
        "CONTEXT_BACKENDS": frozenset(name for e in context for name in (e, *modules[e])),
        "CONTEXT_REFUSED": {
            name: p.profile.context_refused
            for e, p in found.items()
            if p.profile and p.profile.context_refused
            for name in (e, *modules[e])
        },
    }


#: The names `_derived` gives.
_DERIVED = ("LOCAL", "SUPPORTED", "DIALECTS", "NAMED", "MODULES")
_DERIVED += ("CONTEXT", "CONTEXT_BACKENDS", "CONTEXT_REFUSED")


def __getattr__(name: str) -> Any:
    """The sets above are read from the registry on first use, not when this
    module is imported: an engine package may import `sverify.engines.Dialect`
    or `Connection` while the registry loads it (#6018)."""
    if name not in _DERIVED:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    found = _derived()
    globals().update(found)
    return found[name]


def _forget() -> None:
    """Read the sets again on their next use: `_plugins.installed` changed the
    registry."""
    for name in _DERIVED:
        globals().pop(name, None)
    if (engines := sys.modules.get("sverify.engines")) is not None:
        vars(engines).pop("ENGINES", None)


_ON_CHANGE.append(_forget)


#: The environment variable that names the engine plans run on where a call
#: names none (#5003).
ENGINE_VARIABLE = "SVERIFY_ENGINE"


def default() -> str:
    """The engine that runs plans where a call names none: the one
    `SVERIFY_ENGINE` names, or else the only installed engine that runs plans
    (U-2026-12-22-default-engine, amending ruling 405 D1). It never depends on
    the order the engines were found in. `verify` needs none; running a plan
    does.

    Raises:
        EngineMissingError: `SVERIFY_ENGINE` names an engine sverify installs
            as an extra that is not installed.
        ValueError: `SVERIFY_ENGINE` names no installed engine that runs
            plans, or one that runs them only where a call names it; or it is
            unset and no such engine, or several, are installed.
    """
    import os

    from sverify import _plugins

    found = _plugins.plugins()
    local = sorted(e for e, p in found.items() if p.runner and p.runner.local)
    installed = ", ".join(local) or "none"
    if named := os.environ.get(ENGINE_VARIABLE):
        if named in local:
            return named
        if missing := not_installed(named):
            raise missing
        if (p := found.get(named)) is not None and p.runner:
            raise ValueError(
                f"{named!r} can't be the default engine ({ENGINE_VARIABLE}={named!r}): name it "
                f"in the call, engine={named!r}, or set the variable to one of: {installed}"
            )
        raise ValueError(
            f"{ENGINE_VARIABLE}={named!r} names no installed engine that runs plans "
            f"(installed: {installed})"
        )
    if len(local) == 1:
        return local[0]
    if not local:
        raise ValueError(
            "no engine that runs plans is installed: install one, e.g. "
            "pip install 'sverify[duckdb]' or 'sverify[polars]'"
        )
    raise ValueError(
        f"several engines run plans here ({installed}) and the call names none: "
        f"pass engine=..., or set {ENGINE_VARIABLE} to one of them"
    )


def sql_dialect() -> Callable[[], Any]:
    """The SQL dialect of the engine that runs plans where a call names none,
    or where it has none (or no engine is installed), DuckDB's.

    Raises:
        EngineMissingError: DuckDB's writer is needed and its extra is not
            installed.
        ValueError: Several engines run plans here and none is the default
            (`default`), as running the plan would.
    """
    from sverify import _plugins

    local = any(p.runner and p.runner.local for p in _plugins.plugins().values())
    return _dialect(default() if local else None)


def condition_dialect() -> Callable[[], Any]:
    """The SQL dialect of a condition `verify` suggests: `sql_dialect`'s, or
    DuckDB's where no engine is the default. `verify` needs no engine, so it
    never refuses for want of one (#5003)."""
    try:
        engine = default()
    except (ValueError, EngineMissingError):
        engine = None
    return _dialect(engine)


def _dialect(engine: str | None) -> Callable[[], Any]:
    """`engine`'s SQL dialect, or DuckDB's where it has none or is None."""
    from sverify import _plugins

    found = _plugins.plugins()
    dialect = found[engine].dialect if engine is not None else None
    if dialect is None:
        default_sql = found.get(SQL_DIALECT)
        dialect = default_sql.dialect if default_sql is not None else None
    if dialect is None:
        raise not_installed(SQL_DIALECT) or EngineMissingError(
            f"engine {SQL_DIALECT!r} is not installed: pip install 'sverify[{SQL_DIALECT}]'"
        )
    return dialect


def translations() -> dict[str, str]:
    """The translation from the portable profile to each engine that has one of its
    own, with what makes it sound: every engine a route may reach. It is the
    installed engines', so it decides where a plan runs, never whether it is
    verified: a portable verdict reads the checker's own engines
    (`_lean_tables.checker_engines`, #3652)."""
    return {
        e: p.profile.translation
        for e, p in plugins().items()
        if p.profile and p.profile.translation
    }


def rows(plugin: Any) -> str:
    """What `plugin`'s runner and dialect write for the rows (`to_sql`'s
    `rows`): its dialect's (`Dialect.rows`), or Lean's order where it writes
    no SQL."""
    from sverify import _plugins

    dialect = _plugins.writes(plugin)
    return "sequence" if dialect is None else dialect.rows


def title(engine: str) -> str:
    """`engine`'s name as prose writes it (`"DuckDB"`)."""
    p = plugins().get(engine)
    return p.title if p is not None and p.title else engine
