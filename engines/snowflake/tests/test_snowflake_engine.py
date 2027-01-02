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
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import duckdb
import pyarrow as pa
import pytest

import sverify_snowflake

#: The versions are in the package's manifest (`poe snowflake-manifest`).
needs_manifest = pytest.mark.skipif(
    sverify_snowflake.manifest() is None, reason="no Snowflake manifest built"
)


def test_the_package_registers_snowflake() -> None:
    from sverify.engines import plugins
    from sverify_snowflake.dialect import SNOWFLAKE

    plugin = plugins()["snowflake"]
    assert plugin is sverify_snowflake.PROFILE
    assert plugin.profile is not None and plugin.runner is sverify_snowflake.RUNNER
    assert plugin.store is None  # it keeps no pipeline state
    assert plugin.dialect is not None and plugin.dialect() is SNOWFLAKE
    assert plugin.runner.fired_check is not None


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


class _Statements:
    """A cursor that keeps the statements it is given."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str) -> None:
        self.statements.append(sql)


def test_a_binary_column_is_not_loaded() -> None:
    from sverify_snowflake.engine import load

    cur = _Statements()
    table = pa.table({"id": [1], "v": pa.array([b"p"], pa.binary())})
    with pytest.raises(TypeError, match="the column v of t holds binary values"):
        load(cur, "t", table)
    assert cur.statements == []
    load(cur, "t", table.set_column(1, "v", pa.array(["{}"])))
    assert "NUMBER(38,0)" in cur.statements[0] and "VARCHAR" in cur.statements[0]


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

    def __init__(self, version: str | None) -> None:
        self.version, self.queries = version, []

    def cursor(self) -> _Connection:
        return self

    def execute(self, sql: str) -> _Connection:
        self.queries.append(sql)
        return self

    def fetchone(self) -> tuple[str | None]:
        return (self.version,)


@needs_manifest
def test_the_version_is_read_on_the_connection_a_run_uses(monkeypatch) -> None:
    """`Runner.run_version` (#4276): on a caller's connection each time; on
    this package's, opened for the run and read once."""
    from sverify import routes
    from sverify_snowflake import engine

    read = sverify_snowflake.RUNNER.run_version
    assert read is not None
    caller = _Connection("1.0.0")
    assert read(caller) == "1.0.0" and read(caller) == "1.0.0"
    assert caller.queries == ["SELECT CURRENT_VERSION()"] * 2
    own = _Connection("10.40.102")
    monkeypatch.setattr(engine, "connection", lambda: own)
    monkeypatch.setattr(sverify_snowflake, "_own_version", None)
    assert routes.run_version("snowflake") == "10.40.102"
    assert routes.run_version("snowflake") == "10.40.102"
    assert own.queries == ["SELECT CURRENT_VERSION()"]
    with pytest.raises(routes.EngineVersionError, match="snowflake 1.0.0 is outside the range"):
        routes.check_version("snowflake", read(caller))


class _Parameters:
    """A connection that answers `SHOW PARAMETERS IN SESSION`."""

    description = (SimpleNamespace(name="key"), SimpleNamespace(name="value"))

    def cursor(self) -> _Parameters:
        return self

    def execute(self, sql: str) -> _Parameters:
        assert sql == "SHOW PARAMETERS IN SESSION"
        return self

    def fetchall(self) -> list[tuple[str, str]]:
        return [("TIMEZONE", "UTC"), ("QUOTED_IDENTIFIERS_IGNORE_CASE", "false")]


def test_the_settings_are_read_where_no_connection_is_open_yet(monkeypatch) -> None:
    """Ruling 687: the reader opens this package's connection, as the version's does."""
    from sverify_snowflake import engine

    monkeypatch.setattr(engine, "connection", _Parameters)
    read = sverify_snowflake.RUNNER.read_settings
    assert read is not None
    assert read(["TIMEZONE"], None) == {"TIMEZONE": "utc"}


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


class _Cursor:
    """A cursor that records what it runs and answers with one column."""

    def __init__(self, kind: str = "FIXED", rows: Any = (), precision: int = 38, scale: int = 0):
        from types import SimpleNamespace

        from snowflake.connector.constants import FIELD_NAME_TO_ID

        self.sql: list[str] = []
        self.rows = [(v,) for v in rows]
        self.description = [
            SimpleNamespace(
                name="v", type_code=FIELD_NAME_TO_ID[kind], precision=precision, scale=scale
            )
        ]

    def cursor(self) -> _Cursor:
        return self

    def execute(self, sql: str) -> _Cursor:
        self.sql.append(sql)
        return self

    def fetchall(self) -> list:
        return self.rows


def _result(kind: Any, sf: str, *rows: Any) -> pa.ChunkedArray:
    from sverify_snowflake.engine import _arrow

    return _arrow(_Cursor(sf, rows), [kind]).column("v")


def test_a_result_has_the_types_of_the_plans_columns() -> None:
    """#4359 U38, U39, #4492 Y18, Y28: Snowflake describes a decimal of scale 0 as it
    does an integer, and an array's elements not at all."""
    pytest.importorskip("snowflake.connector")
    from sverify.sql.core import Dec, Lst

    big = 10**37
    assert _result(Dec(38, 0), "FIXED", big, None) == pa.chunked_array(
        [pa.array([Decimal(big), None], pa.decimal128(38, 0))]
    )
    assert _result("int", "FIXED", 7, None).type == pa.int64()
    # Neither a number of 17 digits nor a trailing zero passes through a double.
    prices = _result(Lst(Dec(20, 3)), "ARRAY", "[12345678901234567.125, 1.5, undefined]")
    assert prices.type == pa.list_(pa.decimal128(20, 3))
    assert prices.to_pylist() == [[Decimal("12345678901234567.125"), Decimal("1.500"), None]]
    for rows in ((), (None,), ("[]",), ("[undefined]",)):
        assert _result(Lst("int"), "ARRAY", *rows).type == pa.list_(pa.int64()), rows
    days = _result(Lst("date"), "ARRAY", '["0001-01-02"]')
    assert days.to_pylist() == [[dt.date(1, 1, 2)]]
    # A list whose elements the plan does not type keeps what its values say.
    assert _result(Lst(None), "ARRAY", "[1]").type == pa.list_(pa.int64())


def test_loading_quotes_names_as_the_written_sql_does() -> None:
    """#4492 Y29: a double quote in a table's or a column's name is doubled."""
    from sverify_snowflake.engine import load

    cur: Any = _Cursor.__new__(_Cursor)
    cur.sql = []
    load(cur, 'a"b', pa.table({'c"d': [1]}))
    assert cur.sql == [
        'CREATE OR REPLACE TEMPORARY TABLE "a""b" ("c""d" NUMBER(38,0))',
        'INSERT INTO "a""b" SELECT 1',
    ]


def test_early_years_are_written_with_four_digits() -> None:
    """#4492 Y51: glibc's `%Y` writes year 1 as `1`."""
    from sverify_snowflake.engine import literal

    assert literal(dt.date(1, 2, 3), pa.date32()) == "CAST('0001-02-03' AS DATE)"
    assert (
        literal(dt.datetime(1, 2, 3), pa.timestamp("us"))
        == "CAST('0001-02-03 00:00:00.000000' AS TIMESTAMP_NTZ(6))"
    )


@pytest.mark.parametrize(
    ("micros", "text"),
    [
        # glibc's `%Y` writes year 1 as `1`; the writer pads it.
        (-62_135_596_800_000_000, "0001-01-01 00:00:00.000000"),
        (1_767_225_599_000_001, "2025-12-31 23:59:59.000001"),
        (253_402_300_799_999_999, "9999-12-31 23:59:59.999999"),
    ],
)
def test_a_timestamp_literal_has_no_time_zone(micros: int, text: str) -> None:
    from sverify_snowflake.dialect import SNOWFLAKE

    assert SNOWFLAKE.timestamp_lit(micros) == f"CAST('{text}' AS TIMESTAMP_NTZ(6))"


def test_a_timestamp_literal_of_another_form_is_not_passed_on(monkeypatch) -> None:
    """Passed on, `TIMESTAMP '…'` would be the session's type, which may have a zone."""
    from sverify.sql.core import Dialect
    from sverify_snowflake.dialect import SNOWFLAKE

    monkeypatch.setattr(Dialect, "timestamp_lit", lambda self, micros: "CAST('x' AS TIMESTAMP)")
    with pytest.raises(AssertionError, match="another form"):
        SNOWFLAKE.timestamp_lit(0)


def test_a_qualified_table_is_read_by_the_name_it_is_loaded_as() -> None:
    """#4492: the loader created `"a.b"` and the plan read `"a"."b"`."""
    pytest.importorskip("snowflake.connector")
    from sverify_snowflake import engine

    names = {"names": ["k"], "struct": {"types": [{"i64": {}}]}}
    read = {"read": {"baseSchema": names, "namedTable": {"names": ["a", "b"]}}}
    plan = {"relations": [{"root": {"input": read, "names": ["k"]}}]}
    cur = _Cursor("FIXED", [1])
    out = engine.run(plan, {"a.b": pa.table({"k": [1]})}, cur)
    assert out.column(0).to_pylist() == [1]
    created, _, query, dropped = cur.sql
    name = created.split()[5]
    assert name in query and '"a"."b"' not in query
    assert dropped == f"DROP TABLE IF EXISTS {name}"
    assert read["read"]["namedTable"]["names"] == ["a", "b"]  # the caller's plan is not renamed


class _Session:
    """A connection whose one session is a DuckDB cursor, which runs the package's own
    statements one at a time. A query waits until `reads` runs have loaded their tables."""

    def __init__(self, reads: int = 1) -> None:
        self.db, self.lock = duckdb.connect(), threading.Lock()
        self.loaded = threading.Barrier(reads)

    def cursor(self) -> _SessionCursor:
        return _SessionCursor(self)

    def tables(self) -> list[str]:
        rows = self.db.execute("SELECT table_name FROM duckdb_tables()").fetchall()
        return [name for (name,) in rows]


class _SessionCursor:
    def __init__(self, session: _Session) -> None:
        self.session, self.rows = session, []

    def execute(self, sql: str) -> _SessionCursor:
        if sql.startswith(("SELECT", "WITH")):
            self.session.loaded.wait(20)
        with self.session.lock:
            self.rows = self.session.db.execute(sql).fetchall()
        return self


def _orders() -> tuple[dict, Any]:
    """A plan that reads the column `v` of `orders`, and its table with one value."""
    names = {"names": ["v"], "struct": {"types": [{"string": {}}]}}
    read = {"read": {"baseSchema": names, "namedTable": {"names": ["orders"]}}}
    plan = {"relations": [{"root": {"input": read, "names": ["v"]}}]}
    return plan, lambda v: {"orders": pa.table({"v": [v]})}


@pytest.fixture
def rows_as_they_are(monkeypatch) -> None:
    """The stand-in session has no type codes to read a result by."""
    from sverify_snowflake import engine

    monkeypatch.setattr(engine, "_arrow", lambda cur, outputs: cur.rows)


@pytest.mark.usefixtures("rows_as_they_are")
def test_two_runs_on_one_session_read_their_own_tables() -> None:
    """#6832: both created `orders`, and each read what the later one had loaded."""
    from sverify_snowflake import engine

    plan, table = _orders()
    session = _Session(reads=2)
    with ThreadPoolExecutor(2) as pool:
        runs = [pool.submit(engine.run, plan, table(v), session) for v in ("a", "b")]
        assert [r.result() for r in runs] == [[("a",)], [("b",)]]
    assert session.tables() == []


@pytest.mark.usefixtures("rows_as_they_are")
def test_a_run_leaves_the_callers_tables_alone() -> None:
    """#6832: on the caller's connection a run replaced their temporary table of the
    plan's name, and left its own behind."""
    from sverify_snowflake import engine

    plan, table = _orders()
    session = _Session()
    session.db.execute("CREATE TEMPORARY TABLE orders AS SELECT 'mine' AS v")
    assert engine.run(plan, table("a"), session) == [("a",)]
    assert session.tables() == ["orders"]
    assert session.db.execute("FROM orders").fetchall() == [("mine",)]


def test_a_failed_run_drops_its_tables_and_keeps_its_error(monkeypatch) -> None:
    from sverify_snowflake import engine

    plan, table = _orders()
    session = _Session()

    def fails(cur: Any, outputs: Any) -> None:
        raise ValueError("the read failed")

    monkeypatch.setattr(engine, "_arrow", fails)
    with pytest.raises(ValueError, match="the read failed"):
        engine.run(plan, table("a"), session)
    assert session.tables() == []

    def lost(cur: Any, outputs: Any) -> None:
        session.db.close()
        raise ValueError("the session is gone")

    monkeypatch.setattr(engine, "_arrow", lost)
    with pytest.raises(ValueError, match="the session is gone"):
        engine.run(plan, table("a"), session)


@pytest.mark.usefixtures("rows_as_they_are")
def test_an_error_names_the_table_as_the_user_does() -> None:
    from sverify_snowflake import engine

    plan, _ = _orders()
    with pytest.raises(TypeError, match="the column v of orders holds binary values"):
        engine.run(plan, {"orders": pa.table({"v": [b"a"]})}, _Session())


@needs_manifest
def test_the_version_error_names_only_versions_it_accepts() -> None:
    """#4359 U65: the error names the range the profile states, and no other."""
    import re

    from sverify import routes

    with pytest.raises(routes.EngineVersionError) as raised:
        routes.check_version("snowflake", "1.0.0")
    assert re.findall(r">=([\d.]+),<([\d.]+)", str(raised.value)) == [("10.40.102", "11.0")]


@pytest.mark.parametrize(
    ("answer", "enabled"),
    [
        (
            '[{"name":"2026_08","isEnabled":true},{"name":"2026_07","isEnabled":true}]',
            "2026_07, 2026_08",
        ),
        (
            '[{"name":"2026_07","isEnabled":true},{"name":"2026_08","isEnabled":false}]',
            "2026_07",
        ),
        ("[]", "none"),
    ],
)
def test_the_enabled_bundles_are_read(answer: str, enabled: str) -> None:
    pytest.importorskip("snowflake.connector")
    from sverify_snowflake.engine import enabled_bundles

    assert enabled_bundles(_Connection(answer)) == enabled


@pytest.mark.parametrize(
    "answer",
    [
        '[{"name":"2026_07"}]',
        '["2026_07"]',
        '[{"name":null,"isEnabled":true}]',
        "null",
        "{}",
        "",
        None,
    ],
)
def test_an_answer_in_another_form_is_unreadable(answer: str | None) -> None:
    """A run then warns: a published package can't be fixed for a new form."""
    pytest.importorskip("snowflake.connector")
    from sverify_snowflake.engine import enabled_bundles

    assert enabled_bundles(_Connection(answer)) == "unreadable"


def test_bundles_a_role_may_not_read_are_unreadable(monkeypatch) -> None:
    pytest.importorskip("snowflake.connector")
    from snowflake.connector.errors import ProgrammingError

    from sverify_snowflake.engine import enabled_bundles

    def refuse(self: _Connection, sql: str) -> _Connection:
        raise ProgrammingError("insufficient privileges")

    monkeypatch.setattr(_Connection, "execute", refuse)
    assert enabled_bundles(_Connection("")) == "unreadable"


def test_a_list_column_is_read_and_not_written() -> None:
    """The engine gives an ARRAY's elements by their type (#4359), a list of lists too."""
    from sverify.sql.core import Lst, Unsupported
    from sverify_snowflake.dialect import SNOWFLAKE

    for kind in (Lst("int"), Lst(Lst("date")), Lst(None)):
        SNOWFLAKE.read_kind(kind)
        with pytest.raises(Unsupported, match="lists are not yet supported"):
            SNOWFLAKE.type_name(kind)
    with pytest.raises(Unsupported, match="time zone"):
        SNOWFLAKE.read_kind(Lst(Lst("instant")))


@pytest.mark.parametrize(
    "query",
    [
        "SELECT k FROM r ORDER BY xs, k LIMIT 1",
        "SELECT k, row_number() OVER (ORDER BY xs, k) AS v FROM r",
        "SELECT k, rank() OVER (PARTITION BY k ORDER BY xs DESC) AS v FROM r",
    ],
)
def test_a_sort_on_a_list_is_refused(query: str) -> None:
    """#3004: the profile leaves open where a NULL in a list sorts."""
    import ibis

    import sverify as sv
    from sverify.routes import RouteError

    r = ibis.table({"k": "int64", "xs": "array<int64>"}, name="r")
    report = sv.verify(sv.sql(query, tables={"r": r}))
    with pytest.raises(RouteError, match="sort keys with lists"):
        report.to_sql("snowflake")
    # A list that isn't a sort key is still read.
    plain = sv.verify(sv.sql("SELECT k, xs FROM r ORDER BY k", tables={"r": r}))
    assert "ORDER BY" in plain.to_sql("snowflake")


@pytest.mark.parametrize(
    ("dtype", "why"),
    [
        ("array<string>", "lists are not yet supported"),
        ("timestamp('UTC')", "a timestamp with a time zone is not yet supported"),
        ("timestamp(9)", "a timestamp in nanoseconds is not yet supported"),
    ],
)
def test_a_null_of_a_type_without_a_form_is_refused(dtype: str, why: str) -> None:
    """The NULL was written without its type (#6370)."""
    import ibis

    import sverify as sv

    t = ibis.table({"k": "int64"}, name="t")
    report = sv.verify(t.select(o=ibis.null(dtype)))
    with pytest.raises(sv.errors.RouteError, match=why):
        report.to_sql("snowflake")
