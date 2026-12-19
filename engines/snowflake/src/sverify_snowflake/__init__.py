"""sverify's Snowflake engine: Snowflake's profile, its checker, its SQL writer
(`sverify_snowflake.dialect`) and the runner on a Snowflake connection
(`sverify_snowflake.engine`), registered as the `ProfilePlugin` `PROFILE`
under the entry-point group `sverify.profiles`.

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
import re
from pathlib import Path
from typing import Any

from sverify.profiles import PLUGIN_API as _CORE_API
from sverify.profiles import RANGE_GUARD, Profile, ProfilePlugin, Runtime, Setting

# An engine built from main beside PyPI's sverify of the same version number
# fails deep inside sverify (#1585): check the interface first.
PLUGIN_API = 18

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


_version_checked: Any = None
"""This package's connection whose server version a verified run checked."""


def _run(
    con: Any,
    plan_json: str,
    session: Any,
    *,
    keep: bool,
    finite: Any,
    tie_free: bool,
    verified: bool = False,
    **_: Any,
) -> Any:
    """`sverify.engines.run(con, plan, "snowflake")`: the plan's tables from the
    connection, run on `session` (a Snowflake connection) or this package's
    (`engine.connection`). A run is collected (`keep` keeps nothing on
    Snowflake).

    A verified run (`verified`) checks the server's version first where the
    route could not (`Runtime.verified`): on a caller's connection, each
    time, and on this package's until a verified run has checked it, whether
    or not an unverified run opened it before (#4276)."""
    global _version_checked
    from sverify.engines.plan import read_tables
    from sverify.routes import check_version
    from sverify_snowflake import engine

    conn = session if session is not None else engine.connection()
    if verified and (session is not None or conn is not _version_checked):
        check_version("snowflake", _server_version(conn))
        if session is None:
            _version_checked = conn
    tables = {t: con._arrow[t] for t in read_tables(json.loads(plan_json))}
    return engine.run(plan_json, tables, conn, deterministic=tie_free, finite=finite)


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
    return _server_version(engine.connection())


def _server_version(conn: Any) -> str | None:
    """`CURRENT_VERSION()` on `conn`."""
    row = conn.cursor().execute("SELECT CURRENT_VERSION()").fetchone()
    return str(row[0]) if row else None


def _restore(setting: Setting) -> str:
    v = setting.expected[0]
    value = f"'{v.upper()}'" if isinstance(v, str) else str(v).upper()
    return f"ALTER SESSION SET {setting.name} = {value}"


#: What a route through this profile rests on, as its line names it.
TRANSLATION = (
    "sverify's Snowflake SQL writer, with shims where Snowflake differs from the "
    "portable semantics; Engine.snowflake_sound proves the generated lowering, and until the "
    "writer reads it (#2979) the written SQL is not proved"
)


class SnowflakeRuntime(Runtime[Any]):
    """Snowflake's runs (`sverify.profiles.Runtime`). Snowflake keeps no
    pipeline state: it leaves `merge` and the operations that group rows
    abstract, so `sverify._store.store_for` refuses a refresh on it by name."""

    version = staticmethod(_version)
    restore = staticmethod(_restore)
    run = staticmethod(_run)
    verified = True
    session = staticmethod(_is_session)
    modules = ("snowflake.connector",)
    read_settings = staticmethod(_read_settings)


def _dialect() -> Any:
    from sverify_snowflake.dialect import SNOWFLAKE

    return SNOWFLAKE


#: Snowflake's error for `raise_`'s guard, a failed cast that quotes the
#: string (`sverify_snowflake.dialect`), within the first line of its text:
#: the guard writes `sverify: <message>: <value>`. The value is data, so only
#: the message is kept.
_FIRED = re.compile(r"\A[^\n]{0,120}?\bvalue 'sverify: (?P<message>[^:\n']+): ")


def _fired_check(error: BaseException) -> str | None:
    m = _FIRED.match(str(error))
    return m["message"] if m else None


#: Where a refusal points that no issue of its own tracks.
COVERAGE = (
    "see the open coverage issues, "
    "https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage"
)


#: Snowflake's plugin: its profile, its SQL writer (`sverify_snowflake.dialect`)
#: and its runtime. `to_sql` reads `context_native` from the dialect, which
#: leaves it empty: a plan that reads the context is refused there (ruling
#: 395), as Snowflake's functions are not stated never to be NULL (ruling 391,
#: M5).
PROFILE = ProfilePlugin(
    "snowflake",
    title="Snowflake",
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
    dialect=_dialect,
    runtime=SnowflakeRuntime,
    refuses={
        "sverify_raise": (
            "Snowflake's SQL of the date guards grows past what it runs: a date from "
            "columns writes 208 MB of nested CASEs",
            COVERAGE,
        )
    },
    guards=(RANGE_GUARD,),
    fired_check=_fired_check,
)
