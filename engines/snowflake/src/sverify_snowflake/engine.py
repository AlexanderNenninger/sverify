"""Run a plan on Snowflake: the SQL `sverify.sql.to_sql` writes in the
`SNOWFLAKE` dialect, over the connection's tables loaded as temporary tables
of the Snowflake session.

The connection is a `snowflake.connector` connection the caller passes as
the engine, or, for the engine `"snowflake"`, one this module opens through
a named connection of the Snowflake CLI's `~/.snowflake/config.toml`
(`$SNOWFLAKE_CONNECTION_NAME`, else the file's default): the connector reads
the account and the credential itself, so none passes through this code.
A connection this module opens gets the session parameters the profile is
stated for (`SESSION`); one the caller passes is checked against `SETTINGS`
and refused where it differs, as Spark's session is.

Tables are temporary tables named as the plan names them: no other session
sees them, and none outlives the session. Each run loads them again.
"""

from __future__ import annotations

import functools
import json
import os
import re
from collections.abc import Mapping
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
    "QUOTED_IDENTIFIERS_IGNORE_CASE": "FALSE",
    "WEEK_START": "0",
    "WEEK_OF_YEAR_POLICY": "0",
    "QUERY_TAG": "'sverify'",
}


#: A JSON string, or a bare `undefined` outside any string.
_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\bundefined\b')


def _json_loads(text: str) -> Any:
    """`json.loads` of Snowflake's text, whose `undefined` values are NULL."""
    return json.loads(_JSON_TOKEN.sub(lambda m: "null" if m[0] == "undefined" else m[0], text))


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


def _no_nanoseconds(t: pa.DataType) -> None:
    """Refuse a naive nanosecond timestamp: the column and its literals hold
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
        return f"CAST('{v:%Y-%m-%d %H:%M:%S.%f}' AS TIMESTAMP_NTZ(6))"
    if pa.types.is_date(t):
        return f"CAST('{v:%Y-%m-%d}' AS DATE)"
    if pa.types.is_time(t):
        return f"CAST('{v.isoformat()}' AS TIME(9))"
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        # SELECTs load the rows, not VALUES, which takes constants only.
        return "ARRAY_CONSTRUCT(" + ", ".join(literal(x, t.value_type) for x in v) + ")"
    raise TypeError(f"no Snowflake literal for {t} here")


def load(cur: Any, name: str, table: pa.Table, batch: int = 500) -> None:
    """Table `name` as a temporary table of the session, replacing one of
    that name."""
    cols = ", ".join(f'"{f.name}" {sql_type(f.type)}' for f in table.schema)
    cur.execute(f'CREATE OR REPLACE TEMPORARY TABLE "{name}" ({cols})')
    rows = table.to_pylist()
    for i in range(0, len(rows), batch):
        selects = " UNION ALL ".join(
            "SELECT " + ", ".join(literal(r[f.name], f.type) for f in table.schema)
            for r in rows[i : i + batch]
        )
        cur.execute(f'INSERT INTO "{name}" {selects}')


def _arrow(cur: Any) -> pa.Table:
    """The result as Arrow: integers as 64 bits, timestamps in microseconds,
    as the other engines give them."""
    from snowflake.connector.constants import FIELD_ID_TO_NAME

    rows = cur.fetchall()
    fields, cols = [], []
    for i, c in enumerate(cur.description or []):
        kind = FIELD_ID_TO_NAME.get(c.type_code, "")
        values = [r[i] for r in rows]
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
    temporary tables of the plan's names. `conn` is a `snowflake.connector`
    connection; default `connection()`."""
    from sverify.sql.core import to_sql
    from sverify_snowflake.dialect import SNOWFLAKE

    sql = to_sql(plan, SNOWFLAKE, deterministic=deterministic, finite=finite)
    cur = (conn or connection()).cursor()
    for name, table in tables.items():
        load(cur, name, table)
    cur.execute(sql)
    return _arrow(cur)
