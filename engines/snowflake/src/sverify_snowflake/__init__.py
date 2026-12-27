"""sverify's Snowflake engine: Snowflake's profile, its checker, its SQL writer
(`sverify_snowflake.dialect`), the front-end that reads its SQL
(`sverify_snowflake.sql`) and the runner on a Snowflake connection
(`sverify_snowflake.engine`), registered as the `EnginePlugin` `PROFILE`
under the entry-point group `sverify.engines`.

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
from itertools import combinations
from pathlib import Path
from typing import Any

import ibis.expr.datatypes as dt
from ibis.backends.sql.datatypes import SnowflakeType as IbisSnowflakeType

from sverify.engines import (
    EnginePlugin,
    Profile,
    Runner,
    Setting,
    SQLFrontEnd,
    UnsupportedError,
)
from sverify.engines.plan import RANGE_GUARD, function_names

__all__ = ["ASSUMES", "PROFILE", "SETTINGS", "TRANSLATION", "checker"]

#: The Snowflake versions the profile is stated for.
VERSIONS = ("10.40.102", "10.41.102", "10.42.104", "10.44.101", "10.44.109")

#: The versions a run goes ahead on: Snowflake upgrades an account by itself, so
#: a version in the range that is not one of `VERSIONS` warns. A later version
#: found to change a value the profile states lowers the upper bound.
VERSION_RANGE = (VERSIONS[0], "11.0")

#: The behaviour change bundles that were enabled where the profile was checked.
#: A bundle changes what an account computes without a new version.
BUNDLES = ("2026_07",)
_BUNDLES_SETTING = "BEHAVIOR_CHANGE_BUNDLES"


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
#: identifier. It leaves neither the NULL placement of a sort key nor the kind of a
#: timestamp open, but the SQL the front-end reads may (`ASSUMES`).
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
        "TIME_INPUT_FORMAT",
        ("auto",),
        "refuse",
        affects="how the written time literals are read",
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
        "refuse",
        affects="where NULLs sort in Snowflake SQL that doesn't say",
    ),
    Setting(
        "TIMESTAMP_TYPE_MAPPING",
        ("timestamp_ntz",),
        "refuse",
        affects="which type TIMESTAMP is in Snowflake SQL",
    ),
    # Not a parameter: `engine.enabled_bundles` reads it. An account may have any
    # of `BUNDLES` disabled, or part of a release already.
    Setting(
        _BUNDLES_SETTING,
        tuple(
            ", ".join(c) or "none"
            for n in range(len(BUNDLES) + 1)
            for c in combinations(BUNDLES, n)
        ),
        "warn",
        affects="what Snowflake computes, without a new version",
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


_own_version: tuple[Any, str | None] | None = None
"""This package's connection and the server version read on it."""


def _run_version(session: Any) -> str | None:
    """The server's version on the connection a run uses: `session`, or this
    package's, opened here so the run reuses it, and read once (#4276)."""
    global _own_version
    from sverify_snowflake import engine

    if session is not None:
        return _server_version(session)
    conn = engine.connection()
    if _own_version is None or _own_version[0] is not conn:
        _own_version = (conn, _server_version(conn))
    return _own_version[1]


def _read_settings(names: Any, session: Any) -> dict[str, Any]:
    from sverify_snowflake import engine

    # This package's own connection, once opened, has `engine.SESSION`.
    opened = engine.connection.cache_info().currsize > 0
    conn = session if session is not None else engine.connection() if opened else None
    if conn is None:
        return {}
    values = engine.session_parameters(conn, [n for n in names if n != _BUNDLES_SETTING])
    if _BUNDLES_SETTING in names:
        values[_BUNDLES_SETTING] = engine.enabled_bundles(conn)
    return values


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


#: The parameters whose values Snowflake SQL is read under.
_READ = (
    "DATE_INPUT_FORMAT",
    "QUOTED_IDENTIFIERS_IGNORE_CASE",
    "DEFAULT_NULL_ORDERING",
    "TIMESTAMP_TYPE_MAPPING",
)

#: What the front-end assumes (`sverify_snowflake.sql`): `_READ` as `SETTINGS` expects
#: them, which a run on a session checks. No session shows a collation: a database, a
#: schema, a table or a column may have one, and with it text compares otherwise.
ASSUMES = f"Snowflake {VERSIONS[0]} to {VERSIONS[-1]} SQL under " + ", ".join(
    [f"{s.name}={str(s.expected[0]).upper()}" for s in SETTINGS if s.name in _READ]
    + ["no collation on the columns read (DEFAULT_DDL_COLLATION unset)"]
)


def _whole(cls: Any, nullable: bool | None = None) -> dt.Decimal:
    return dt.Decimal(38, 0, nullable=nullable)


class SnowflakeType(IbisSnowflakeType):
    """Ibis's Snowflake types, with a number as Snowflake has it: `NUMBER` without
    parameters is `NUMBER(38,0)`, and every integer type is a name of it. Ibis reads
    a number of scale 0 as 64 bits."""

    default_decimal_precision = 38
    default_decimal_scale = 0

    @classmethod
    def _from_sqlglot_DECIMAL(
        cls, precision: Any = None, scale: Any = None, nullable: bool | None = None
    ) -> dt.Decimal:
        p = 38 if precision is None else int(precision.this.this)
        s = 0 if scale is None else int(scale.this.this)
        return dt.Decimal(p, s, nullable=nullable)

    _from_sqlglot_TINYINT = classmethod(_whole)
    _from_sqlglot_SMALLINT = classmethod(_whole)
    _from_sqlglot_INT = classmethod(_whole)
    _from_sqlglot_BIGINT = classmethod(_whole)


#: A name of the decimal type that states no precision: SQLGlot reads it as `(38, 0)`.
_BARE_NUMBER = re.compile(r"NUMBER|DECIMAL|NUMERIC|DEC", re.IGNORECASE)


def reads(t: Any) -> bool:
    """The types of the values the front-end reads: numbers of a known scale, doubles,
    text, booleans, dates and timestamps without a zone."""
    if t.is_timestamp():
        return t.timezone is None
    if t.is_decimal():
        return t.precision is not None
    return (
        t.is_integer()
        or t.is_float64()
        or t.is_string()
        or t.is_boolean()
        or t.is_date()
        or t.is_null()
    )


def opaque(t: Any) -> dt.DataType:
    """`t` as a column's type: itself, or binary where the front-end doesn't read it
    (`reads`). A binary column is opaque (D67): the plan keeps it in its place, so every
    other column keeps its own, and no step may use its value."""
    return t if reads(t) else dt.Binary(nullable=t.nullable)


class SnowflakeColumn(SnowflakeType):
    """The type names of a table's columns, as a schema file or a catalog states them. A
    column of a type the front-end doesn't read is `opaque`. So is one listed as `NUMBER`
    alone: in a cast that is `NUMBER(38,0)`, but the column may have any scale."""

    @classmethod
    def from_string(cls, text: str, nullable: bool | None = None) -> dt.DataType:
        if _BARE_NUMBER.fullmatch(text.strip()):
            return dt.Binary(nullable=nullable is not False)
        return opaque(super().from_string(text, nullable))


def _lift(query: str, schemas: Any, semantics: str) -> Any:
    """Snowflake's SQL lifted to a plan (`sverify_snowflake.sql`, no connection)."""
    from sverify_snowflake.sql import lift_snowflake

    return lift_snowflake(query, schemas, semantics)


#: Snowflake's SQL front-end (`sverify_snowflake.sql`), which needs no connection.
FRONT_END = SQLFrontEnd("snowflake", _lift, assumes=ASSUMES, types=SnowflakeColumn)


#: What a route through this profile rests on, as its line names it.
TRANSLATION = (
    "sverify's Snowflake SQL writer, with shims where Snowflake differs from the "
    "portable semantics; Engine.snowflake_sound proves the generated lowering, and until the "
    "writer reads it (#2979) the written SQL is not proved"
)


def _dialect() -> Any:
    from sverify_snowflake.dialect import SNOWFLAKE

    return SNOWFLAKE


#: Snowflake's error for `raise_`'s guard, a failed cast that quotes the
#: string (`sverify_snowflake.dialect`), within the first line of its text:
#: the guard writes `sverify: <message>: <value>`. Only the cast's own error
#: counts, named by the type the guard casts to (NUMBER and FLOAT read as
#: numeric), with no quote before it: another error that quotes the same text,
#: such as one about a value or one quoting the SQL, is not a guard (#4605).
#: The value is data, so only the message is kept.
_FIRED = re.compile(
    r"\A[^\n']{0,120}?\b(?:Numeric value|Boolean value|Date|Time|Timestamp) "
    r"'sverify: (?P<message>[^:\n']+): "
)


def _fired_check(error: BaseException) -> str | None:
    # Only an error Snowflake's own packages raise (the connector's, Snowpark's):
    # another engine's error may quote the same text (#4278).
    if not any(c.__module__.partition(".")[0] == "snowflake" for c in type(error).__mro__):
        return None
    m = _FIRED.match(str(error))
    return m["message"] if m else None


#: Snowflake's runs.
RUNNER = Runner(
    run=_run,
    modules=("snowflake.connector",),
    session=_is_session,
    version=_version,
    run_version=_run_version,
    read_settings=_read_settings,
    restore=_restore,
    fired_check=_fired_check,
)


#: The functions whose value on Snowflake the choice table can't state, by Substrait
#: name, each with the difference: the function reads no option that has the value. The
#: table's rows for them hold only for the plans `_refuse_unstated` admits (ruling 626).
#: `string_agg`'s is #6273.
UNSTATED = {
    "string_agg": (
        "string_agg (group_concat, LISTAGG) under semantics='snowflake': over no values, "
        "no rows or only NULLs, Snowflake's LISTAGG gives an empty string, where sverify's "
        "portable semantics gives NULL "
        "(https://docs.snowflake.com/en/sql-reference/functions/listagg); "
        "verify under semantics='portable' (#6273)"
    ),
}


def _refuse_unstated(plan: Any) -> None:
    """Refuse a plan that names a function of `UNSTATED`, grouped or over a
    window, from any frontend: Snowflake's `Profile.refuse_plan`."""
    for name in function_names(plan, UnsupportedError).values():
        if why := UNSTATED.get(name.partition(":")[0]):
            raise UnsupportedError(why)


#: Where a refusal points that no issue of its own tracks.
COVERAGE = (
    "see the open coverage issues, "
    "https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage"
)


#: Snowflake's plugin: its profile, its SQL writer (`sverify_snowflake.dialect`), its
#: SQL front-end (`FRONT_END`) and its runner. Snowflake keeps no pipeline state, so it
#: names no store and a refresh on it is refused by name. `to_sql` reads `context_native`
#: from the dialect, which leaves it empty: a plan that reads the context is refused there
#: (ruling 395), as Snowflake's functions are not stated never to be NULL (ruling 391, M5).
PROFILE = EnginePlugin(
    engine="snowflake",
    title="Snowflake",
    built_for=20,
    profile=Profile(
        checker=checker(),
        versions=VERSIONS,
        version_range=VERSION_RANGE,
        settings=SETTINGS,
        translation=TRANSLATION,
        # One CURRENT_TIMESTAMP and CURRENT_DATE per statement (ruling 386 K4):
        # plans verified under this profile read `now` and `today` from the
        # context source (D80).
        context_fact="sf-ev-009",
        refuse_plan=_refuse_unstated,
    ),
    dialect=_dialect,
    sql=FRONT_END,
    runner=RUNNER,
    refuses={
        "sverify_raise": (
            "Snowflake's SQL of the date guards grows past what it runs: a date from "
            "columns writes 208 MB of nested CASEs",
            COVERAGE,
        ),
        # Its elementary functions of doubles are not documented to be C's libm,
        # which the Lean model uses, and its bit shifts are not 64-bit.
        **{
            f: (
                f"Snowflake's {f.upper()} is not documented to be C's libm, "
                "which the Lean model uses",
                "",
            )
            for f in (
                *("sqrt", "exp", "ln", "log10", "log2"),
                *("sin", "cos", "tan", "asin", "acos", "atan"),
            )
        },
        "atan2": ("Snowflake's ATAN2 is not documented to be C's libm", ""),
        **{
            f: (f"Snowflake's bit shifts are not 64-bit ({f})", "")
            for f in ("bitwise_shift_left", "bitwise_shift_right")
        },
    },
    guards=(RANGE_GUARD,),
)
