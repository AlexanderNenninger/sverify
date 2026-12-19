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
        (pa.float64(), "FLOAT"),
        (pa.string(), "VARCHAR"),
        (pa.bool_(), "BOOLEAN"),
        (pa.date32(), "DATE"),
        (pa.timestamp("us"), "TIMESTAMP_NTZ"),
    ],
)
def test_column_types(t: pa.DataType, name: str) -> None:
    from sverify_snowflake.engine import sql_type

    assert sql_type(t).startswith(name.split("(")[0])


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
    differ, n = [], 0
    for case in coverage.CASES:
        if case.expected != "verified":
            continue
        plan = written_plan(to_substrait_json(case.build()))
        try:
            duck: Any = _canon(run_plan(con, plan, "duckdb").to_pylist())
        except Exception:
            duck = "raise"
        try:
            got: Any = _canon(run_plan(con, plan, "snowflake").to_pylist())
        except (Unsupported, UnsupportedError):
            continue
        except Exception:
            got = "raise"
        n += 1
        if got != duck:
            differ.append(case.label)
    assert n > 100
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


def test_a_verified_run_checks_the_servers_version_first(monkeypatch) -> None:
    """The first run of a process reads the version on its connection, before
    it loads a table (#4276); an unverified run doesn't ask."""
    import sverify_snowflake
    from sverify.routes import EngineVersionError
    from sverify_snowflake import engine

    loaded = []
    monkeypatch.setattr(engine, "run", lambda *a, **k: loaded.append(a))
    run = sverify_snowflake.SnowflakeRuntime.run
    assert run is not None and sverify_snowflake.SnowflakeRuntime.verified
    old = _Connection("1.0.0")
    with pytest.raises(EngineVersionError, match="snowflake 1.0.0 is outside the range"):
        run(None, '{"relations": []}', old, keep=False, finite=True, tie_free=False, verified=True)
    assert old.queries == ["SELECT CURRENT_VERSION()"] and not loaded
    run(None, '{"relations": []}', old, keep=False, finite=True, tie_free=False)
    assert len(loaded) == 1
    current = _Connection(sverify_snowflake.VERSIONS[0])
    run(None, '{"relations": []}', current, keep=False, finite=True, tie_free=False, verified=True)
    assert len(loaded) == 2


def test_an_unverified_run_opening_the_connection_does_not_skip_the_check(monkeypatch) -> None:
    """This package's connection, opened first by an unverified run (a shared
    margin fill), is still checked by the first verified run, and only by it
    (#4276)."""
    import sverify_snowflake
    from sverify.routes import EngineVersionError
    from sverify_snowflake import engine

    monkeypatch.setattr(engine, "run", lambda *a, **k: None)
    monkeypatch.setattr(sverify_snowflake, "_version_checked", None)
    own = _Connection("1.0.0")
    monkeypatch.setattr(engine, "connection", lambda: own)
    run = sverify_snowflake.SnowflakeRuntime.run
    assert run is not None
    run(None, '{"relations": []}', None, keep=False, finite=True, tie_free=False)
    assert own.queries == []
    with pytest.raises(EngineVersionError):
        run(None, '{"relations": []}', None, keep=False, finite=True, tie_free=False, verified=True)
    own.version = sverify_snowflake.VERSIONS[0]
    for _ in range(2):
        run(None, '{"relations": []}', None, keep=False, finite=True, tie_free=False, verified=True)
    assert own.queries == ["SELECT CURRENT_VERSION()"] * 2
