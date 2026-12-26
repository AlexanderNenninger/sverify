"""SQL from verified Substrait plans: `to_sql(plan, dialect)`; see `sverify.sql.core`.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from typing import Any

from sverify import _engines
from sverify.sql.core import Dialect, Kind, Unsupported, parse_plan, to_sql

#: The dialects `to_sql` writes, by name (`_engines.DIALECTS`).
DIALECTS: tuple[str, ...]


def __getattr__(name: str) -> Any:
    # Read when it is used: importing this module loads no engine (#6018).
    if name == "DIALECTS":
        return _engines.DIALECTS
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def dialect_of(dialect: Any) -> Dialect:
    """The `Dialect` named `dialect` (an installed engine's, `DIALECTS`:
    `"duckdb"`, `"snowflake"`, `"spark"`), `dialect` itself when it is
    one, or for None the default engine's (`sverify._engines.sql_dialect`).

    Raises:
        ValueError: `dialect` names no dialect.
    """
    if isinstance(dialect, Dialect):
        return dialect
    if dialect is None:
        return _engines.sql_dialect()()
    from sverify import _plugins

    p = _plugins.find(dialect) if isinstance(dialect, str) else None
    if p is None or (written := _plugins.writes(p)) is None:
        raise _engines.not_installed(dialect) or ValueError(
            f"unknown dialect {dialect!r}; expected one of {_engines.DIALECTS} or a Dialect"
        )
    return written


__all__ = ["DIALECTS", "Dialect", "Kind", "Unsupported", "dialect_of", "parse_plan", "to_sql"]
