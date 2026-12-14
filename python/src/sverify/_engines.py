"""The engines sverify names, from the installed plugins (#1166, #1189).

Internal: not part of sverify's public API. Every engine, sverify's own
among them, is a `ProfilePlugin` registered under `sverify.profiles`
(`sverify._builtin`); the sets the rest of sverify reads are derived from
them here, once, when sverify is imported. Which engines have a profile of
their own is the checker's (`substrait-check --options`, `"profiles"`);
`tests/test_engines_table.py` checks the types that name them (`Engine`,
`Semantics`) against it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from sverify._unsupported import EngineMissingError
from sverify.profiles import SQL_DIALECT, plugins

# Re-exported: the errors for an engine that is not installed live beside the registry.
from sverify.profiles import _engine_extras as _engine_extras
from sverify.profiles import not_installed as not_installed

_FOUND = plugins()

#: The engines a `Connection` runs plans on (`sverify.engines.ENGINES`).
LOCAL: tuple[str, ...] = tuple(e for e, p in _FOUND.items() if p.runtime and p.runtime.local)
#: The engines sverify supports, local or not: every plugin that runs plans
#: or writes their SQL (a profile alone, Substrait's, is no engine).
SUPPORTED: tuple[str, ...] = tuple(e for e, p in _FOUND.items() if p.runtime or p.dialect)
#: The dialects `to_sql` writes.
DIALECTS: tuple[str, ...] = tuple(e for e, p in _FOUND.items() if p.dialect)
#: Every engine sverify names: each plugin's.
NAMED: frozenset[str] = frozenset(_FOUND)
#: The modules each engine needs.
MODULES: Mapping[str, tuple[str, ...]] = {
    e: p.runtime.modules if p.runtime else () for e, p in _FOUND.items()
}
#: The engines whose plans read the context source (`Profile.context_fact`).
CONTEXT: frozenset[str] = frozenset(
    e for e, p in _FOUND.items() if p.profile and p.profile.context_fact
)
#: The Ibis backends of those engines, by the engine's name or a module it
#: runs on (Spark's `pyspark`).
CONTEXT_BACKENDS: frozenset[str] = frozenset(name for e in CONTEXT for name in (e, *MODULES[e]))

#: The engines whose Ibis backend gives each `now()` its own value, by the
#: engine's name or a module it runs on, with the fact that says so
#: (`Profile.context_refused`).
CONTEXT_REFUSED: Mapping[str, str] = {
    name: p.profile.context_refused
    for e, p in _FOUND.items()
    if p.profile and p.profile.context_refused
    for name in (e, *MODULES[e])
}


def default() -> str:
    """The engine that runs plans where none is named: the installed one that
    says so (`ProfilePlugin.default`), or else the only local one. It never
    depends on the order the engines were found in (ruling 405, D1). `verify`
    needs none; running a plan does.

    Raises:
        ValueError: No engine that runs plans is installed, or several are
            and not exactly one says it is the default.
    """
    from sverify import profiles

    found = profiles.plugins()
    local = sorted(e for e, p in found.items() if p.runtime and p.runtime.local)
    named = [e for e in local if found[e].default]
    if len(named) == 1:
        return named[0]
    if not named and len(local) == 1:
        return local[0]
    if not local:
        raise ValueError(
            "no engine that runs plans is installed: install one, e.g. "
            "pip install 'sverify[duckdb]' or 'sverify[polars]'"
        )
    which = ", ".join(named or local)
    raise ValueError(
        f"no default engine among {which}: "
        + ("each says it is the default" if named else "none says it is the default")
        + "; name one (engine=...)"
    )


def sql_dialect() -> Callable[[], Any]:
    """The SQL dialect of the engine that runs plans, or where it has none (or
    none is installed: `verify` needs no engine), DuckDB's.

    Raises:
        EngineMissingError: DuckDB's writer is needed and its extra is not
            installed.
    """
    from sverify import profiles

    found = profiles.plugins()
    # No local engine: DuckDB's writer. Several and no default: `default()`
    # raises, as running the plan would.
    local = any(p.runtime and p.runtime.local for p in found.values())
    dialect = found[default()].dialect if local else None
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
    return plugin.dialect().rows if plugin.dialect is not None else "sequence"


def title(engine: str) -> str:
    """`engine`'s name as prose writes it (`"DuckDB"`)."""
    p = plugins().get(engine)
    return p.title if p is not None and p.title else engine
