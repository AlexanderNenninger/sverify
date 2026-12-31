"""Run a plan on Snowflake: the SQL `sverify.sql.to_sql` writes in the
`SNOWFLAKE` dialect, over the connection's tables loaded as temporary tables
of the Snowflake session.

The connection is a `snowflake.connector` connection the caller passes as
the engine, or, for the engine `"snowflake"`, one this module opens through
a named connection of the Snowflake CLI's `~/.snowflake/config.toml`
(`$SNOWFLAKE_CONNECTION_NAME`, else the file's default): the connector reads
the account and the credential itself, so none passes through this code.
A connection this module opens gets the session parameters the profile is
stated for (`SESSION`); one the caller passes is checked against the profile's settings
and refused where it differs, as Spark's session is.

Tables are temporary tables under names of the run's own, which no other session
sees. Each run loads them again and drops them when it ends.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import functools
import json
import os
import re
import uuid
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

import pyarrow as pa

#: The session a connection this module opens runs in: the one the profile is
#: stated for.
SESSION: Mapping[str, str] = {
    "TIMEZONE": "'UTC'",
    "TIMESTAMP_TYPE_MAPPING": "'TIMESTAMP_NTZ'",
    "DEFAULT_NULL_ORDERING": "'LAST'",
    "DATE_INPUT_FORMAT": "'AUTO'",
    "TIMESTAMP_INPUT_FORMAT": "'AUTO'",
    "TIME_INPUT_FORMAT": "'AUTO'",
    "QUOTED_IDENTIFIERS_IGNORE_CASE": "FALSE",
    "WEEK_START": "0",
    "WEEK_OF_YEAR_POLICY": "0",
    "ROWS_PER_RESULTSET": "0",
    "QUERY_TAG": "'sverify'",
}


#: A JSON string, or a bare `undefined` outside any string.
_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\bundefined\b')


def _json_loads(text: str, **kwargs: Any) -> Any:
    """`json.loads` of Snowflake's text, whose `undefined` values are NULL."""
    text = _JSON_TOKEN.sub(lambda m: "null" if m[0] == "undefined" else m[0], text)
    return json.loads(text, **kwargs)


@functools.cache
def connection() -> Any:
    """The connection the engine `"snowflake"` runs on: one per process."""
    import snowflake.connector

    name = os.environ.get("SNOWFLAKE_CONNECTION_NAME")
    conn = (
        snowflake.connector.connect(connection_name=name) if name else snowflake.connector.connect()
    )
    conn.cursor().execute(
        "ALTER SESSION SET " + ", ".join(f"{k} = {v}" for k, v in SESSION.items())
    )
    return conn


def is_connection(obj: Any) -> bool:
    return type(obj).__module__.startswith("snowflake.connector")


def session_parameters(conn: Any, names: Any) -> dict[str, Any]:
    """The session's values of `names` (`SHOW PARAMETERS IN SESSION`), as
    Python values: booleans and the rest as text, lower case."""
    cur = conn.cursor()
    cur.execute("SHOW PARAMETERS IN SESSION")
    cols = [c.name.lower() for c in cur.description]
    values = {r[cols.index("key")]: r[cols.index("value")] for r in cur.fetchall()}
    out: dict[str, Any] = {}
    for n in names:
        v = values.get(n)
        out[n] = (
            {"true": True, "false": False}.get(str(v).lower(), str(v).lower())
            if v is not None
            else None
        )
    return out


def enabled_bundles(conn: Any) -> str:
    """The names of the behaviour change bundles enabled on the account, in order,
    as `"2026_07, 2026_08"`; `"none"`, or `"unreadable"` where Snowflake refuses to
    say or answers in a form this package doesn't know."""
    from snowflake.connector.errors import ProgrammingError

    try:
        row = (
            conn.cursor().execute("SELECT SYSTEM$SHOW_ACTIVE_BEHAVIOR_CHANGE_BUNDLES()").fetchone()
        )
        bundles = json.loads(row[0])
        if not isinstance(bundles, list):
            return "unreadable"
        names = sorted(b["name"] for b in bundles if b["isEnabled"])
        return ", ".join(names) or "none"
    except (ProgrammingError, KeyError, TypeError, ValueError):  # a JSONDecodeError is a ValueError
        return "unreadable"


def _no_nanoseconds(t: pa.DataType) -> None:
    """Refuse a nanosecond timestamp: the column and its literals hold
    microseconds, so distinct values would collapse."""
    if pa.types.is_timestamp(t) and t.unit == "ns":
        raise TypeError(f"no Snowflake column type for {t} here: it holds microseconds")


def sql_type(t: pa.DataType) -> str:
    _no_nanoseconds(t)
    if pa.types.is_boolean(t):
        return "BOOLEAN"
    if pa.types.is_integer(t):
        return "NUMBER(38,0)"
    if pa.types.is_floating(t):
        return "FLOAT"
    if pa.types.is_decimal(t):
        return f"NUMBER({t.precision},{t.scale})"
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return "VARCHAR"
    if pa.types.is_timestamp(t) and t.tz is None:
        return "TIMESTAMP_NTZ(6)"
    if pa.types.is_date(t):
        return "DATE"
    if pa.types.is_time(t):
        return "TIME(9)"
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        _no_nanoseconds(t.value_type)
        return "ARRAY"
    raise TypeError(f"no Snowflake column type for {t} here")


def literal(v: Any, t: pa.DataType) -> str:
    from sverify_snowflake.dialect import SNOWFLAKE as d

    if v is None:
        return "NULL"
    if pa.types.is_boolean(t):
        return "TRUE" if v else "FALSE"
    if pa.types.is_integer(t):
        return str(int(v))
    if pa.types.is_floating(t):
        return d.float_lit(float(v))
    if pa.types.is_decimal(t):
        return f"CAST('{v}' AS NUMBER({t.precision},{t.scale}))"
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return d.str_lit(v)
    if pa.types.is_timestamp(t):
        _no_nanoseconds(t)
        # `isoformat` pads the year on every platform; glibc's `%Y` writes year 1 as `1`.
        return f"CAST('{v.isoformat(sep=' ', timespec='microseconds')}' AS TIMESTAMP_NTZ(6))"
    if pa.types.is_date(t):
        return f"CAST('{v.isoformat()}' AS DATE)"
    if pa.types.is_time(t):
        return f"CAST('{v.isoformat()}' AS TIME(9))"
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        # SELECTs load the rows, not VALUES, which takes constants only.
        return "ARRAY_CONSTRUCT(" + ", ".join(literal(x, t.value_type) for x in v) + ")"
    raise TypeError(f"no Snowflake literal for {t} here")


def load(
    cur: Any, name: str, table: pa.Table, batch: int = 500, *, called: str | None = None
) -> None:
    """Table `name` as a temporary table of the session, replacing one of
    that name. The names are quoted as the written SQL quotes them. An error calls the
    table `called`, the user's name for it, where that is not `name`."""
    from sverify_snowflake.dialect import SNOWFLAKE as d

    for f in table.schema:
        if pa.types.is_binary(f.type) or pa.types.is_large_binary(f.type):
            raise TypeError(
                f"the column {f.name} of {called or name} holds {f.type} values, which a run "
                "on Snowflake does not load yet: leave the column out of the table, or store it "
                "as text"
            )
    cols = ", ".join(f"{d.quote(f.name)} {sql_type(f.type)}" for f in table.schema)
    cur.execute(f"CREATE OR REPLACE TEMPORARY TABLE {d.quote(name)} ({cols})")
    rows = table.to_pylist()
    for i in range(0, len(rows), batch):
        selects = " UNION ALL ".join(
            "SELECT " + ", ".join(literal(r[f.name], f.type) for f in table.schema)
            for r in rows[i : i + batch]
        )
        cur.execute(f"INSERT INTO {d.quote(name)} {selects}")


#: The Arrow type of a column of each scalar kind the writer names (`sverify.sql.Kind`).
_ARROW_TYPES: Mapping[Any, pa.DataType] = {
    "int": pa.int64(),
    "float": pa.float64(),
    "str": pa.string(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "time": pa.timestamp("us"),
    "tod": pa.time64("us"),
}


def _arrow_type(kind: Any) -> pa.DataType | None:
    """The Arrow type of a column the plan gives `kind`; None where the plan does not
    say it, for a column or for the elements of a list."""
    from sverify.sql.core import Dec, Lst

    if isinstance(kind, Dec):
        return pa.decimal128(kind.p, kind.s)
    if isinstance(kind, Lst):
        elem = _arrow_type(kind.elem)
        return None if elem is None else pa.list_(elem)
    return _ARROW_TYPES.get(kind)


def _element(v: Any, t: pa.DataType) -> Any:
    """A number the connector gives, or a value of an ARRAY's JSON with its numbers
    read as `Decimal`, as Arrow type `t` takes it. JSON has no dates: Snowflake writes
    them as text."""
    if v is None:
        return None
    if pa.types.is_list(t):
        return [_element(x, t.value_type) for x in v]
    if pa.types.is_integer(t):
        return int(v) if v == int(v) else v  # Arrow refuses a fraction
    if pa.types.is_decimal(t):
        return Decimal(v)
    if pa.types.is_floating(t):
        return float(v)
    if isinstance(v, str) and pa.types.is_timestamp(t):
        return dt.datetime.fromisoformat(v)
    if isinstance(v, str) and pa.types.is_date(t):
        return dt.date.fromisoformat(v)
    if isinstance(v, str) and pa.types.is_time(t):
        return dt.time.fromisoformat(v)
    return v


def _arrow(cur: Any, kinds: Sequence[Any] = ()) -> pa.Table:
    """The result as Arrow, each column of the type its kind in the plan names
    (`kinds`): an integer as 64 bits, a decimal at its own precision and scale, a list
    of its element type also where no row says it. Snowflake's own description tells
    a `NUMBER(38,0)` integer from a decimal by neither, so it types only a column
    whose kind the plan does not say."""
    from snowflake.connector.constants import FIELD_ID_TO_NAME

    rows = cur.fetchall()
    fields, cols = [], []
    for i, c in enumerate(cur.description or []):
        kind = FIELD_ID_TO_NAME.get(c.type_code, "")
        values = [r[i] for r in rows]
        known = _arrow_type(kinds[i]) if i < len(kinds) else None
        if known is not None:
            if pa.types.is_list(known):
                values = [
                    None if v is None else _json_loads(v, parse_float=Decimal) for v in values
                ]
            values = [_element(v, known) for v in values]
            fields.append(pa.field(c.name, known))
            cols.append(pa.array(values, known))
            continue
        if kind == "FIXED" and (c.scale or 0) == 0:
            t: pa.DataType = pa.int64()
            values = [None if v is None else int(v) for v in values]
        elif kind == "FIXED":
            t = pa.decimal128(c.precision or 38, c.scale)
            values = [None if v is None else Decimal(v) for v in values]
        elif kind == "REAL":
            t = pa.float64()
        elif kind == "TEXT":
            t = pa.string()
        elif kind == "BOOLEAN":
            t = pa.bool_()
        elif kind == "DATE":
            t = pa.date32()
        elif kind == "TIMESTAMP_NTZ":
            t = pa.timestamp("us")
        elif kind == "TIME":
            t = pa.time64("us")
        elif kind in ("ARRAY", "VARIANT", "OBJECT"):
            # Snowflake differs here: the text is made JSON before parsing.
            values = [None if v is None else _json_loads(v) for v in values]
            t = pa.array(values).type if any(v is not None for v in values) else pa.null()
        else:
            raise TypeError(
                f"{c.name}: Snowflake returned {kind or c.type_code}, "
                "which this runner does not read"
            )
        fields.append(pa.field(c.name, t))
        cols.append(pa.array(values, t))
    return pa.Table.from_arrays(cols, schema=pa.schema(fields))


def run(
    plan: str | dict,
    tables: Mapping[str, pa.Table],
    conn: Any = None,
    *,
    deterministic: bool = False,
    finite: Any = True,
) -> pa.Table:
    """Run a Substrait JSON plan on Snowflake over `tables`, loaded as
    temporary tables. `conn` is a `snowflake.connector` connection; default
    `connection()`. The tables have names that only this run uses and are dropped when it
    ends: a temporary table is the session's, so under the plan's name it would replace
    that of a run beside it, or the caller's own (#6832)."""
    from sverify.engines.plan import rename_tables
    from sverify.sql.core import kinds, parse_plan, to_sql
    from sverify_snowflake.dialect import SNOWFLAKE

    # A copy to rename; `copy.deepcopy` recurses too deep on a long union.
    parsed = json.loads(plan if isinstance(plan, str) else json.dumps(plan))
    names = {name: f"__sverify_{uuid.uuid4().hex}" for name in tables}
    rename_tables(parsed, names)
    sql = to_sql(parsed, SNOWFLAKE, deterministic=deterministic, finite=finite)
    outputs = kinds(parse_plan(parsed, SNOWFLAKE).root)
    cur = (conn or connection()).cursor()
    try:
        for name, table in tables.items():
            load(cur, names[name], table, called=name)
        cur.execute(sql)
        return _arrow(cur, outputs)
    finally:
        # A drop that fails, as on a session that is gone, hides neither the result nor
        # the run's own error; the session's end drops what is left.
        with contextlib.suppress(Exception):
            for name in names.values():
                cur.execute(f"DROP TABLE IF EXISTS {SNOWFLAKE.quote(name)}")
