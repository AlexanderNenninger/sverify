"""Running plans on Snowflake: `sverify.engines.run(con, plan, "snowflake")`
through this package's runner (`sverify_snowflake.engine`).

Without an account, the plugin's record and the runner's types are checked.
With `SNOWFLAKE_CONNECTION_NAME` set, every verified coverage case
(`sverify_dev.coverage`) runs on the account over a small table of edge values
and is compared with DuckDB's run of the same plan.
"""

from __future__ import annotations

import datetime as dt
import math
import os
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest


def test_the_package_registers_snowflake() -> None:
    import sverify_snowflake
    from sverify.profiles import RANGE_GUARD, plugins
    from sverify_snowflake.dialect import SNOWFLAKE

    plugin = plugins()["snowflake"]
    assert plugin is sverify_snowflake.PROFILE
    assert plugin.profile is not None and plugin.runtime is sverify_snowflake.SnowflakeRuntime
    assert plugin.dialect is not None and plugin.dialect() is SNOWFLAKE
    assert plugin.guards == (RANGE_GUARD,)
    assert plugin.fired_check is not None


def test_the_substring_bound_is_the_plan_readers() -> None:
    from sverify._plan_read import SUBSTR_MAX as core
    from sverify_snowflake.dialect import SUBSTR_MAX

    assert core == SUBSTR_MAX


def test_snowflake_keeps_no_pipeline_state() -> None:
    from sverify._store import store_for

    with pytest.raises(ValueError, match="'snowflake' keeps no pipeline state"):
        store_for("snowflake")


@pytest.mark.parametrize(
    ("t", "name"),
    [
        (pa.int64(), "NUMBER(38,0)"),
        (pa.int8(), "NUMBER(38,0)"),
        (pa.float64(), "FLOAT"),
        (pa.string(), "VARCHAR"),
        (pa.bool_(), "BOOLEAN"),
        (pa.date32(), "DATE"),
        (pa.timestamp("us"), "TIMESTAMP_NTZ(6)"),
        (pa.decimal128(10, 2), "NUMBER(10,2)"),
        (pa.decimal128(38, 0), "NUMBER(38,0)"),
        (pa.time64("ns"), "TIME(9)"),
        (pa.list_(pa.int64()), "ARRAY"),
    ],
)
def test_column_types(t: pa.DataType, name: str) -> None:
    from sverify_snowflake.engine import sql_type

    assert sql_type(t) == name


# The value pools of python/tests/test_backends.py, so the data meets the same edges.
T0 = dt.datetime(2024, 2, 28, 23, 0)
STAMPS = [
    T0 + dt.timedelta(hours=h, minutes=m, microseconds=u)
    for h, m, u in [(0, 0, 0), (1, 30, 5), (49, 0, 999_999), (-24 * 400, 7, 1), (24 * 365, 59, 0)]
] + [
    dt.datetime(1969, 12, 31, 23, 59, 59, 999_999),
    dt.datetime(2021, 1, 3, 12),
    dt.datetime(2000, 2, 29, 0, 0, 0, 1),
    dt.datetime(1970, 1, 1),
    dt.datetime(2024, 12, 30, 6),
]
INTS = [None, -3, -2, -1, 0, 1, 2, 3, 4, 5, 6]
NAMES = [None, "ada", "bob", "", "a%b", "Émile", " cy "]
DOUBLES = [None, 0.0, -0.0, 0.5, 1.5, -2.25, 1e300, math.inf, -math.inf, math.nan]
FLAGS = [None, True, False]


def _edges() -> dict[str, pa.Table]:
    from sverify_dev import coverage

    schema = {name: s.to_pyarrow() for name, s in coverage.T.schema().items()}
    n = len(STAMPS)
    t = {
        "id": [INTS[i % len(INTS)] for i in range(n)],
        "name": [NAMES[i % len(NAMES)] for i in range(n)],
        "amount": [DOUBLES[i % len(DOUBLES)] for i in range(n)],
        "qty": [INTS[(i * 3 + 1) % len(INTS)] for i in range(n)],
        "ts": STAMPS,
        "flag": [FLAGS[i % 3] for i in range(n)],
    }
    u = {"name": ["ada", "bob", None, "Émile", "ada"], "region": ["eu", None, "us", "eu", "us"]}
    return {
        "t": pa.table({k: pa.array(v, schema[k]) for k, v in t.items()}),
        "u": pa.table({k: pa.array(v, pa.string()) for k, v in u.items()}),
        "l": pa.table(
            {
                "k": pa.array([1, 0, None, 2], pa.int64()),
                "xs": pa.array([[1, 2], [], None, [3, None]], pa.list_(pa.int64())),
            }
        ),
        **coverage.MEMTABLES,
    }


def _canon(rows: list[dict]) -> list:
    def v(x: Any) -> Any:
        if isinstance(x, float):
            if math.isnan(x):
                return "NaN"
            if x == 0:
                return 0.0  # one zero (zero_sign, round_zero_sign: ruling 145)
            return round(x, 9) if math.isfinite(x) else x
        if isinstance(x, Decimal):
            return float(x)
        return x

    return sorted((tuple(v(x) for x in r.values()) for r in rows), key=repr)


@pytest.mark.skipif(not os.environ.get("SNOWFLAKE_CONNECTION_NAME"), reason="needs an account")
def test_live_runs_agree_with_duckdb() -> None:
    """Live: `sverify.engines.run(con, plan, "snowflake")` on the account."""
    pytest.importorskip("snowflake.connector")
    from sverify._unsupported import Unsupported, UnsupportedError
    from sverify.engine import connect, put_table, run_plan, written_plan
    from sverify.ibis_substrait import to_substrait_json
    from sverify_dev import coverage

    con = connect()
    for name, table in _edges().items():
        put_table(con, name, table)
    import duckdb
    from snowflake.connector.errors import ProgrammingError

    differ, unsupported, n = [], [], 0
    for case in coverage.CASES:
        if case.expected != "verified":
            continue
        plan = written_plan(to_substrait_json(case.build()))
        try:
            duck: Any = _canon(run_plan(con, plan, "duckdb").to_pylist())
        except duckdb.Error:
            duck = "raise"
        try:
            got: Any = _canon(run_plan(con, plan, "snowflake").to_pylist())
        except (Unsupported, UnsupportedError):
            unsupported.append(case.label)
            continue
        except ProgrammingError:  # the account's SQL error; a connection error fails the test
            got = "raise"
        n += 1
        if got != duck:
            differ.append(case.label)
    assert n > 100, unsupported
    assert differ == []


class _Connection:
    """A Snowflake connection's cursor, as far as the version check reads it."""

    def __init__(self, version: str) -> None:
        self.version, self.queries = version, []

    def cursor(self) -> _Connection:
        return self

    def execute(self, sql: str) -> _Connection:
        self.queries.append(sql)
        return self

    def fetchone(self) -> tuple[str]:
        return (self.version,)


def test_the_version_is_read_on_the_connection_a_run_uses(monkeypatch) -> None:
    """`Runtime.run_version` (#4276): on a caller's connection each time; on
    this package's, opened for the run and read once."""
    import sverify_snowflake
    from sverify import routes
    from sverify_snowflake import engine

    read = sverify_snowflake.SnowflakeRuntime.run_version
    assert read is not None
    caller = _Connection("1.0.0")
    assert read(caller) == "1.0.0" and read(caller) == "1.0.0"
    assert caller.queries == ["SELECT CURRENT_VERSION()"] * 2
    own = _Connection(sverify_snowflake.VERSIONS[0])
    monkeypatch.setattr(engine, "connection", lambda: own)
    monkeypatch.setattr(sverify_snowflake, "_own_version", None)
    assert routes.run_version("snowflake") == sverify_snowflake.VERSIONS[0]
    assert routes.run_version("snowflake") == sverify_snowflake.VERSIONS[0]
    assert own.queries == ["SELECT CURRENT_VERSION()"]
    with pytest.raises(routes.EngineVersionError, match="snowflake 1.0.0 is outside the range"):
        routes.check_version("snowflake", read(caller))


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("[1, undefined, 3]", [1, None, 3]),
        ('{"k": undefined}', {"k": None}),
        ('["x,undefined,y"]', ["x,undefined,y"]),
        (r'["a\"", "undefined", undefined]', ['a"', "undefined", None]),
    ],
)
def test_undefined_is_null_only_outside_strings(text: str, value: Any) -> None:
    from sverify_snowflake.engine import _json_loads

    assert _json_loads(text) == value


@pytest.mark.parametrize("t", [pa.timestamp("ns"), pa.list_(pa.timestamp("ns"))])
def test_nanosecond_timestamps_are_refused_not_truncated(t: pa.DataType) -> None:
    from sverify_snowflake.engine import sql_type

    with pytest.raises(TypeError, match="microseconds"):
        sql_type(t)


def test_a_nanosecond_literal_is_refused() -> None:
    from sverify_snowflake.engine import literal

    with pytest.raises(TypeError, match="microseconds"):
        literal(dt.datetime(2000, 1, 1), pa.timestamp("ns"))


#: An error of Snowflake's connector, as `_fired_check` sees one.
_ConnectorError = type(
    "ProgrammingError", (Exception,), {"__module__": "snowflake.connector.errors"}
)


@pytest.mark.parametrize(
    "text",
    [
        "Numeric value 'sverify: overflow to infinity: inf' is not recognized",
        "100038 (22018): Numeric value 'sverify: division by zero: 0' is not recognized",
        "Boolean value 'sverify: division by zero: 0' is not recognized",
        "Date 'sverify: adding months outside the dates: 1' is not recognized",
        "Timestamp 'sverify: date_bin outside the timestamps: 1' is not recognized",
    ],
)
def test_the_guards_cast_error_is_a_fired_check(text: str) -> None:
    from sverify_snowflake import _fired_check

    assert _fired_check(_ConnectorError(text)) is not None


@pytest.mark.parametrize(
    "text",
    [
        "bad input value 'sverify: customer123: rest'",
        "Invalid value 'sverify: customer123: rest' for parameter 'X'",
        "SQL compilation error: 'X' near CAST('sverify: overflow to infinity: ' AS FLOAT)",
    ],
)
def test_other_errors_quoting_a_guards_text_are_not_fired_checks(text: str) -> None:
    """#4605: only the cast's own error is the guard's."""
    from sverify_snowflake import _fired_check

    assert _fired_check(_ConnectorError(text)) is None
