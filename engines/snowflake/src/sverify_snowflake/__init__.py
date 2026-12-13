"""sverify's Snowflake engine: Snowflake's profile, its checker and the runner
on a Snowflake connection (`sverify_snowflake.engine`), registered as the
`ProfilePlugin` `PROFILE` under the entry-point group `sverify.profiles`. The
record replaces sverify's writer-only one (`sverify._builtin.snowflake`) and
takes its writer from it.

The checker is `substrait-check-snowflake`, sverify's checker over the built-in
profiles and `Engine.snowflake`, built into the wheel by `hatch_build.py`.
With it, `semantics="snowflake"` is verifiable. The proof is
`Engine.snowflake_sound` over the generated lowering `Lowering.snowflake`.
sverify's Snowflake writer does not read that lowering until #2979, so the SQL
a run executes is not yet proved (`TRANSLATION`).

`$SVERIFY_SNOWFLAKE_CHECKER` overrides the checker. In a checkout without a
build of the package, the lake build next to it (`.lake/build/bin/`) serves.
With neither, the plugin names no checker and sverify proves nothing under
`semantics="snowflake"`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sverify._builtin.snowflake import PLUGIN as _WRITER
from sverify.profiles import PLUGIN_API as _CORE_API
from sverify.profiles import Profile, ProfilePlugin, Runtime, Setting

# An engine built from main beside PyPI's sverify of the same version number
# fails deep inside sverify (#1585): check the interface first.
PLUGIN_API = 13

if _CORE_API != PLUGIN_API:
    from importlib.metadata import version

    raise ImportError(
        f"sverify-snowflake needs sverify's plugin interface {PLUGIN_API}, found "
        f"{_CORE_API} in sverify {version('sverify')}: install the "
        "sverify release this package was built for"
    )

__all__ = ["PROFILE", "SETTINGS", "TRANSLATION", "checker"]

#: The Snowflake versions the profile is stated for.
VERSIONS = ("10.40.102", "10.41.102", "10.42.104")


TARGET = "substrait-check-snowflake"


def checker() -> Path | None:
    """The Snowflake checker: `$SVERIFY_SNOWFLAKE_CHECKER`, else the wheel's,
    else a checkout's lake build; None where there is none."""
    if env := os.environ.get("SVERIFY_SNOWFLAKE_CHECKER"):
        return Path(env)
    here = Path(__file__).resolve().parent
    for path in (here / "_bin" / TARGET, here.parents[1] / ".lake" / "build" / "bin" / TARGET):
        if path.is_file():
            return path
    return None


#: The session parameters a routed run checks. The SQL sverify writes reads
#: date and timestamp literals in the default input formats and quotes every
#: identifier; every sort key states its NULL placement, so
#: `DEFAULT_NULL_ORDERING` only warns.
SETTINGS: tuple[Setting, ...] = (
    Setting(
        "DATE_INPUT_FORMAT",
        ("auto",),
        "refuse",
        affects="how the written date literals are read",
    ),
    Setting(
        "TIMESTAMP_INPUT_FORMAT",
        ("auto",),
        "refuse",
        affects="how the written timestamp literals are read",
    ),
    Setting(
        "QUOTED_IDENTIFIERS_IGNORE_CASE",
        (False,),
        "refuse",
        affects="the written quoted column names",
    ),
    Setting(
        "DEFAULT_NULL_ORDERING",
        ("last",),
        "warn",
        affects=(
            "the NULL placement of a key that states none, which the written SQL never leaves open"
        ),
    ),
)


def _run(
    con: Any, plan_json: str, session: Any, *, keep: bool, finite: Any, tie_free: bool, **_: Any
) -> Any:
    """`sverify.engines.run(con, plan, "snowflake")`: the plan's tables from the
    connection, run on `session` (a Snowflake connection) or this package's
    (`engine.connection`). A run is collected (`keep` keeps nothing on
    Snowflake)."""
    from sverify.engines.plan import read_tables
    from sverify_snowflake import engine

    tables = {t: con._arrow[t] for t in read_tables(json.loads(plan_json))}
    return engine.run(plan_json, tables, session, deterministic=tie_free, finite=finite)


def _read_settings(names: Any, session: Any) -> dict[str, Any]:
    from sverify_snowflake import engine

    # This package's own connection, once opened, has `engine.SESSION`.
    opened = engine.connection.cache_info().currsize > 0
    conn = session if session is not None else engine.connection() if opened else None
    return engine.session_parameters(conn, names) if conn is not None else {}


def _is_session(obj: Any) -> bool:
    from sverify_snowflake.engine import is_connection

    return is_connection(obj)


def _version() -> str | None:
    """`CURRENT_VERSION()` of this package's connection, once one is open;
    None before (opening one needs credentials)."""
    from sverify_snowflake import engine

    if engine.connection.cache_info().currsize == 0:
        return None
    row = engine.connection().cursor().execute("SELECT CURRENT_VERSION()").fetchone()
    return str(row[0]) if row else None


def _restore(setting: Setting) -> str:
    v = setting.expected[0]
    value = f"'{v.upper()}'" if isinstance(v, str) else str(v).upper()
    return f"ALTER SESSION SET {setting.name} = {value}"


#: What a route through this profile rests on, as its line names it.
TRANSLATION = (
    "sverify's Snowflake SQL writer, with shims where Snowflake differs from the "
    "reference; Engine.snowflake_sound proves the generated lowering, and until the "
    "writer reads it (#2979) the written SQL is not proved"
)


class SnowflakeRuntime(Runtime[Any]):
    """Snowflake's runs (`sverify.profiles.Runtime`). Snowflake keeps no
    pipeline state: it leaves `merge` and the operations that group rows
    abstract, so `sverify._store.store_for` refuses a refresh on it by name."""

    version = staticmethod(_version)
    restore = staticmethod(_restore)
    run = staticmethod(_run)
    session = staticmethod(_is_session)
    modules = ("snowflake.connector",)
    read_settings = staticmethod(_read_settings)


#: Snowflake's plugin. It replaces sverify's writer-only record whole
#: (`sverify._builtin.snowflake`), so the writer's parts are that record's:
#: its dialect, title, refusals, guards and fired check. `to_sql` reads
#: `context_native` from the dialect, which leaves it empty: a plan that reads
#: the context is refused there (ruling 395), as Snowflake's functions are not
#: stated never to be NULL (ruling 391, M5).
PROFILE = ProfilePlugin(
    "snowflake",
    title=_WRITER.title,
    profile=Profile(
        checker=checker(),
        versions=VERSIONS,
        settings=SETTINGS,
        translation=TRANSLATION,
        # One CURRENT_TIMESTAMP and CURRENT_DATE per statement (ruling 386 K4):
        # plans verified under this profile read `now` and `today` from the
        # context source (D80).
        context_fact="sf-ev-009",
    ),
    dialect=_WRITER.dialect,
    runtime=SnowflakeRuntime,
    functions=_WRITER.functions,
    window_functions=_WRITER.window_functions,
    refuses=_WRITER.refuses,
    guards=_WRITER.guards,
    fired_check=_WRITER.fired_check,
)
