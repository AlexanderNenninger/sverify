"""The context source (D80, ruling 386): `CURRENT_TIMESTAMP` and
`CURRENT_DATE` read from the one-row input `sverify_context`, bound once
per run; keys survive it, contracts cannot name it, and a view that reads
it recomputes every refresh."""

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import _checker, _context, _engines, _plugins, report_json
from sverify.incremental import IncrementalView, NotIncrementalError, Pipeline
from sverify.io import Changes
from sverify.plan_json import Unsupported
from sverify_duckdb.sql import lift_duckdb, reads_context

pytestmark = pytest.mark.backend("duckdb")

ORDERS = {"orders": {"id": "BIGINT", "ts": "TIMESTAMP WITH TIME ZONE", "amount": "BIGINT"}}
KEYED = {"orders": [sv.unique("id")]}


def _verify(sql: str, ensures: list, **kw) -> sv.Report:
    return sv.verify(
        sql,
        tables=ORDERS,
        requires=KEYED,
        ensures=ensures,
        semantics="duckdb",
        counterexamples=0,
        **kw,
    )


@pytest.mark.parametrize(
    ("sql", "column"),
    [
        ("select now() as x from orders", "now"),
        ("select current_timestamp as x from orders", "now"),
        ("select current_date as x from orders", "today"),
        ("select today() as x from orders", "today"),
    ],
)
def test_the_four_spellings_read_the_context(sql: str, column: str) -> None:
    lifted = lift_duckdb(sql, {"orders": ibis.schema({"id": "int64"})})
    assert lifted.context is not None and column in lifted.context
    assert "sverify_context" in json.dumps(lifted.plan)
    assert reads_context(sql) is not None


@pytest.mark.parametrize(
    "sql",
    [
        "select current_timestamp(3) as x from orders",
        "select get_current_timestamp() as x from orders",
        "select random() as x from orders",
        "select uuid() as x from orders",
    ],
)
def test_other_environment_values_stay_refused(sql: str) -> None:
    with pytest.raises(Unsupported, match="another value on every run"):
        lift_duckdb(sql, {"orders": ibis.schema({"id": "int64"})})


def test_a_query_without_them_reads_no_context() -> None:
    plain = lift_duckdb("select id from orders", {"orders": ibis.schema({"id": "int64"})})
    assert plain.context is None
    assert reads_context("select id from orders") is None


def test_a_key_survives_the_context() -> None:
    """K3: the context has one row, so `unique(id)` keeps its proof."""
    for sql in (
        "select id, now() as loaded_at from orders",
        "select id from orders where ts <= current_timestamp",
    ):
        report = _verify(sql, [sv.unique("id")])
        assert report.ensures[0].proved, sql
    count = _verify("select count(*) as n, current_date as d from orders", [sv.max_rows(1)])
    assert count.ensures[0].proved


def test_the_context_key_is_not_the_users_precondition() -> None:
    report = _verify("select id, now() as loaded_at from orders", [sv.unique("id")])
    # The clock's range is listed (ruling 448, C4); the context's key is not.
    assert report.requires == {
        "orders": ["unique(id)"],
        _context.CONTEXT: [
            "now >= TIMESTAMP '1900-01-01' AND now < TIMESTAMP '3000-01-01'",
            "today >= DATE '1900-01-01' AND today < DATE '3000-01-01'",
        ],
    }
    assert any(n.startswith("context: ") for n in report.notes)


@pytest.mark.parametrize(
    "bad",
    [
        {"requires": {"sverify_context": [sv.unique()]}},
        {"tables": {**ORDERS, "sverify_context": {"now": "DATE"}}},
        {"ensures": [sv.references("id", to=("sverify_context", "now"))]},
    ],
)
def test_a_contract_cannot_name_the_context(bad: dict[str, Any]) -> None:
    """K7."""
    args: dict[str, Any] = {"tables": ORDERS, **bad}
    with pytest.raises(ValueError, match="sverify_context"):
        sv.verify("select id, now() as loaded_at from orders", **args)


def test_an_ibis_input_cannot_take_the_contexts_name() -> None:
    """#4352, M1: the report would leave out what the proof assumes of it."""
    t = ibis.table({"a": "int64", "b": "int64"}, name="sverify_context")
    with pytest.raises(ValueError, match="sverify_context is the name of the context"):
        sv.verify(t.select(x=t.a // t.b))

    @sv.transform()
    def ratio(t):
        return t.select(x=t.a // t.b)

    with pytest.raises(ValueError, match="sverify_context is the name of the context"):
        ratio(t)


def test_a_run_binds_the_context_once_and_shows_it() -> None:
    """K5."""
    con = sv.connect()
    now = dt.datetime.now(dt.UTC)
    con.put(
        "orders",
        pa.table(
            {
                "id": pa.array([1, 2], pa.int64()),
                "ts": pa.array([now, now], pa.timestamp("us", tz="UTC")),
                "amount": pa.array([5, 7], pa.int64()),
            }
        ),
    )
    report = _verify("select id, now() as loaded_at, current_date as d from orders", [])
    out = report.run(con)
    assert len(set(out["loaded_at"].to_pylist())) == 1
    bound = report._context_bound
    assert bound["now"] == str(out["loaded_at"][0].as_py())
    assert bound["today"] == str(out["d"][0].as_py())
    assert any(f"now = {bound['now']}" in n for n in report.notes)
    assert not con.has("sverify_context")


@pytest.mark.parametrize(
    ("sql", "want"),
    [
        ("select count(case when ts < now() then 1 end) as n from orders", [(1,)]),
        ("select count(id) filter (where ts < current_timestamp) as n from orders", [(1,)]),
        ("select max(current_date) = max(today()) as n from orders", [(True,)]),
        (
            "select ts < now() as past, count(*) as n from orders group by ts < now()",
            [(False, 1), (True, 1)],
        ),
    ],
)
def test_an_aggregate_reads_the_clock(sql: str, want: list) -> None:
    """In its argument, its FILTER and a grouping key (#5549)."""
    days = [dt.datetime.now(dt.UTC) + dt.timedelta(days=n) for n in (-9, 9)]
    con = sv.connect()
    con.put(
        "orders",
        pa.table(
            {
                "id": pa.array([1, 2], pa.int64()),
                "ts": pa.array(days, pa.timestamp("us", tz="UTC")),
                "amount": pa.array([5, 7], pa.int64()),
            }
        ),
    )
    out = _verify(sql, []).run(con)
    assert sorted(tuple(r.values()) for r in out.to_pylist()) == want


NOT_NULL = {"orders": {"id": "BIGINT NOT NULL", "amount": "BIGINT NOT NULL"}}


@pytest.mark.parametrize("semantics", [None, "duckdb"])
@pytest.mark.parametrize(
    "sql",
    [
        "select id, now() as x from orders",
        "select id, current_date as x from orders",
        # snowflake-demo's audit columns (#3255, #1098's census).
        "select id, current_timestamp as x from orders where amount > 0",
        "select id, amount, current_timestamp as x from (select * from orders) o",
    ],
)
def test_the_context_is_never_null(sql: str, semantics: str | None) -> None:
    """Ruling 391: the context has one non-null row, so the scalar subquery
    that reads it is never NULL (`Knowledge.minRows`, `leftJoinRight`)."""
    report = sv.verify(
        sql, tables=NOT_NULL, ensures=[_.x.notnull()], semantics=semantics, counterexamples=0
    )
    assert report.ensures[0].proved, sql


def test_ibis_now_is_never_null() -> None:
    t = ibis.table({"id": "!int64"}, name="orders")
    report = sv.verify(t.select("id", x=ibis.now()), ensures=[_.x.notnull()], counterexamples=0)
    assert report.ensures[0].proved
    assert report._context is not None and not report._context.field("now").nullable


@pytest.mark.parametrize(
    "sql",
    [
        # A user table states no lower bound: it may be empty.
        "select id, (select max(amount) from orders) as x from orders",
        # A left join under a condition other than TRUE may miss its one row.
        "select o.id, c.n as x from orders o left join (select count(*) as n from orders) c "
        "on o.id = c.n",
        "select o.id, c.now as x from orders o left join (select now() as now) c on o.id > 0",
    ],
)
def test_other_scalar_subqueries_stay_nullable(sql: str) -> None:
    """Ruling 391, M6: the lower bound is the context's alone, and only a
    left join on TRUE keeps its right side's nullability."""
    report = sv.verify(sql, tables=NOT_NULL, ensures=[_.x.notnull()], counterexamples=0)
    assert not report.ensures[0].proved, sql


TWO_READS = "select id, now() as a, current_timestamp as b, current_date as d from orders"


def test_to_sql_binds_the_context_to_the_engines_own_functions() -> None:
    """Ruling 395: a CTE `sverify_context` first in the statement, at the
    functions' native types; the SQL runs and every read is one value."""
    import duckdb

    report = _verify(TWO_READS, [])
    sql = report.to_sql()
    assert sql.startswith("-- sverify_context is the engine's own CURRENT_TIMESTAMP")
    assert (
        'WITH "sverify_context" AS (SELECT CURRENT_TIMESTAMP AS "now", CURRENT_DATE AS "today")'
        in sql
    )
    assert "CAST(CURRENT_TIMESTAMP" not in sql
    assert report.to_sql() == sql
    con = duckdb.connect()
    con.execute(
        "create table orders as select 1 as id, now() as ts, 5 as amount "
        "union all select 2, now(), 7"
    )
    rows = con.execute(sql).fetchall()
    assert len(rows) == 2
    assert len({(a, b, d) for _, a, b, d in rows}) == 1
    assert all(a == b for _, a, b, _ in rows)


def test_to_sql_merges_the_context_into_an_existing_with() -> None:
    import duckdb

    sql = _verify(
        "with big as (select id from orders where amount > 5) "
        "select id, now() as a from big where now() is not null",
        [],
    ).to_sql()
    assert sql.count("WITH") == 1
    assert sql.split("WITH", 1)[1].lstrip().startswith('"sverify_context" AS')
    con = duckdb.connect()
    con.execute("create table orders as select 1 as id, now() as ts, 9 as amount")
    assert len(con.execute(sql).fetchall()) == 1


def _bind(sql: str, dialect: str = "duckdb") -> str:
    from sverify.sql import dialect_of

    return _verify(TWO_READS, [])._bind_context(sql, dialect_of(dialect))


def test_a_leading_comment_does_not_hide_the_with() -> None:
    sql = _bind("-- written by the plan\nWITH t AS (SELECT 1 AS x) SELECT x FROM t")
    assert sql.count("WITH") == 1 and sql.index("sverify_context") < sql.index("t AS (SELECT 1")


def test_to_sql_refuses_a_dialect_without_the_one_value_fact(
    state_engine: Callable[..., None],
) -> None:
    state_engine("duckdb")
    with pytest.raises(ValueError, match="no engine fact that gives them one value per statement"):
        _bind("select 1")


def test_to_sql_refuses_a_fact_that_does_not_say_never_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    from sverify_duckdb.dialect import DuckDBDialect

    monkeypatch.setattr(DuckDBDialect, "context_native", {})
    with pytest.raises(ValueError, match="does not say that they are never NULL"):
        _bind("select 1")


def test_to_sql_refuses_more_than_one_statement() -> None:
    with pytest.raises(ValueError, match="more than one statement"):
        _bind("select 1; select 2")


def test_to_sql_refuses_a_context_type_that_is_not_the_functions() -> None:
    """Ibis's `now()` is a zoneless `timestamp`; DuckDB's function gives a
    `timestamp with time zone` (D74), so the binding would change the value."""
    report = _verify(TWO_READS, [])
    assert report._context is not None
    report._context = pa.schema(
        [pa.field("now", pa.timestamp("us"), nullable=False), report._context.field("today")]
    )
    from sverify.sql import dialect_of

    with pytest.raises(
        ValueError,
        match=r"column 'now' has type timestamp\[us\], where duckdb's own function gives "
        r"timestamp\[us, tz=UTC\]",
    ):
        report._bind_context("select 1", dialect_of("duckdb"))


@needs_repo
def test_each_plugins_never_null_row_matches_its_fact() -> None:
    """The dialect's `context_native` is the fact's statement that the
    functions are never NULL, at the types the lift reads: the two cannot
    drift."""
    from sverify import _plugins

    for name, plugin in _plugins.plugins().items():
        native = plugin.dialect().context_native if plugin.dialect else {}
        if not native:
            continue
        fact_id = _checker.engine_entry(plugin).context_fact
        assert fact_id, name
        fact = json.loads(
            next((ROOT / "engines" / name / "facts").glob(f"{fact_id}.json")).read_text()
        )
        probes = [
            e
            for p in fact["provenance"]
            if p["method"] == "probe"
            for e in p["evidence"]
            if "IS NULL" in e.get("sql", "") and "typeof" not in e["sql"]
        ]
        assert probes, f"{fact_id} has no never-NULL probe"
        assert all(e["observed"].startswith("false") for e in probes), name
        assert set(native) == {"now", "today"}, name


def test_the_native_types_are_the_ones_the_sql_lift_reads() -> None:
    from sverify import _plugins
    from sverify_duckdb.sql import DUCKDB_SQL

    assert DUCKDB_SQL.context is not None
    read = _context.schema(DUCKDB_SQL.context).to_pyarrow()
    native = _plugins.plugins()["duckdb"].dialect().context_native  # type: ignore[misc]
    assert {f.name: str(f.type) for f in read} == {c: t for c, (_, t) in native.items()}


def test_the_report_json_keeps_the_context() -> None:
    """The report writes the context it reads as the schema describes it, and
    reads it back."""
    jsonschema = pytest.importorskip("jsonschema")

    report = _verify("select id, now() as loaded_at from orders", [])
    written = report_json.to_json(report)
    schema = Path(sv.__file__).resolve().parent / "schemas" / "report.schema.json"
    jsonschema.validate(written, json.loads(schema.read_text(encoding="utf-8")))
    assert written["context"]["columns"]
    back = report_json.from_json(written)
    assert back._context == report._context


def test_ibis_now_reads_the_context() -> None:
    t = ibis.table({"id": "int64", "ts": "timestamp"}, name="orders")
    expr = t.filter(t.ts <= ibis.now()).select("id", d=ibis.today())
    report = sv.verify(expr, requires=KEYED, ensures=[sv.unique("id")], counterexamples=0)
    assert report.ensures[0].proved
    assert report._context is not None
    assert report._context.field("now").type == pa.timestamp("us")


def test_bind_types_each_column_as_the_plan_reads_it() -> None:
    at = dt.datetime(2026, 12, 10, 23, 30, tzinfo=dt.UTC)
    zoned = pa.schema([("now", pa.timestamp("us", tz="UTC")), ("today", pa.date32())])
    plain = pa.schema([("now", pa.timestamp("us")), ("today", pa.date32())])
    assert _context.bind(zoned, at).to_pylist() == [{"now": at, "today": at.date()}]
    assert _context.bind(plain, at)["now"][0].as_py() == at.replace(tzinfo=None)


def test_a_view_reading_the_context_recomputes_every_refresh() -> None:
    """K6: no delta rules, recomputed on every run, and it says why (#742)."""
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    view = Pipeline(con).view("v", "select id, now() as at from orders")
    assert view.strategy == "recompute and diff"
    assert view.cause is not None and "CURRENT_TIMESTAMP" in view.cause
    (first,) = {r[1] for r in view.rows()}
    view.pipeline.apply({"orders": Changes(inserts=[(2,)])})
    ats = {r[1] for r in view.rows()}
    assert len(view.rows()) == 2 and len(ats) == 1  # one binding per run
    assert min(ats) > first
    assert "bound to now = " in (view.cause or "")


@pytest.mark.parametrize(
    "sql",
    [
        "select * from generate_series(date '2020-01-01', current_date, interval 1 day) t(d)",
        "select * from range(0, epoch(current_date)::bigint) t(i)",
    ],
)
def test_a_spine_ending_at_the_context_stays_refused(sql: str) -> None:
    """K9: an end bound from the context is not a constant (#321)."""
    with pytest.raises(Unsupported, match="constant bounds"):
        lift_duckdb(sql, {})


def test_a_refusal_quotes_the_function_as_written() -> None:
    with pytest.raises(Unsupported, match=r"^TYPEOF\(CAST\(NOW\(\) AS timestamptz_ns\)\)"):
        lift_duckdb("select typeof(cast(now() as timestamptz_ns)) as t", {})


def test_a_standalone_view_reading_the_context_is_refused() -> None:
    """A standalone view refuses a query without delta rules (K6)."""
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    with pytest.raises(NotIncrementalError, match="CURRENT_TIMESTAMP"):
        IncrementalView(con, "select id, now() as at from orders", "v")


def test_each_run_binds_the_context_afresh() -> None:
    """K5: a second run on one connection binds a new row and shows it; a
    binding the connection held is put back."""
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    report = sv.verify(
        "select id, now() as at from orders",
        tables={"orders": {"id": "BIGINT"}},
        semantics="duckdb",
        counterexamples=0,
    )
    first = report.run(con)["at"][0].as_py()
    bound = report._context_bound["now"]
    second = report.run(con)["at"][0].as_py()
    assert second > first
    assert report._context_bound["now"] == str(second) != bound
    held = _context.bind(report._context, dt.datetime(2000, 1, 1, tzinfo=dt.UTC))
    con.put("sverify_context", held)
    third = report.run(con)["at"][0].as_py()
    assert third > second
    restored = con.get("sverify_context")
    assert isinstance(restored, pa.Table) and restored.equals(held)


def test_ibis_under_spark_semantics_reads_the_context() -> None:
    """K4: Spark, and Ibis's PySpark backend, give one value per query
    (spark-current-timestamp-per-query)."""
    t = ibis.table({"id": "int64", "ts": "timestamp"}, name="orders")
    expr = t.filter(t.ts <= ibis.now()).select("id", d=ibis.today())
    report = sv.verify(
        expr, semantics="spark", requires=KEYED, ensures=[sv.unique("id")], counterexamples=0
    )
    assert report.ensures[0].proved
    assert report._context is not None


@pytest.mark.parametrize("bound", [False, True])
@pytest.mark.parametrize("call", [ibis.now, ibis.today])
def test_ibis_under_polars_stays_refused_citing_its_fact(call: Any, bound: bool) -> None:
    """K4: Ibis's Polars backend gives each call a value of its own
    (polars-current-timestamp-per-query), under Polars's semantics or with
    tables bound to Polars."""
    if bound:
        pl = pytest.importorskip("polars")
        con = ibis.polars.connect()
        con.create_table("orders", pl.DataFrame({"id": [1]}))
        t, semantics = con.table("orders"), None
    else:
        t, semantics = ibis.table({"id": "int64"}, name="orders"), "polars"
    with pytest.raises(
        Unsupported,
        match=r"is not supported: the (time|date) differs.*polars-current-timestamp-per-query",
    ):
        sv.verify(t.select("id", x=call()), semantics=semantics, counterexamples=0)


@pytest.mark.parametrize("semantics", ["polars", "spark"])
def test_sql_under_another_engines_semantics_is_refused_first(semantics: str) -> None:
    """K4: `verify` refuses SQL under Polars's or Spark's semantics before it
    reads the context."""
    with pytest.raises(ValueError, match="SQL is DuckDB's"):
        sv.verify(
            "select id, now() as x from orders",
            tables={"orders": {"id": "BIGINT"}},
            semantics=semantics,
        )


def test_a_table_named_like_the_context_is_refused() -> None:
    schemas = {"sverify_context": ibis.schema({"now": "timestamp"})}
    with pytest.raises(Unsupported, match="give the table another name|name of the input"):
        lift_duckdb("select now from sverify_context", schemas)


def test_a_sql_step_reads_the_context() -> None:
    """`sverify.sql` as a step: `verify` supplies the context its lift reads,
    and a run binds it."""
    t = ibis.table({"id": "int64"}, name="orders")
    step = sv.sql(
        "select id, now() as at, today() as d from orders", semantics="duckdb", tables={"orders": t}
    )
    report = sv.verify(
        step, semantics="duckdb", requires=KEYED, ensures=[sv.unique("id")], counterexamples=0
    )
    assert report.ensures[0].proved
    assert report._context is not None
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1, 2], pa.int64())}))
    out = report.run(con)
    assert len(set(out["at"].to_pylist())) == 1
    assert report._context_bound["today"] == str(out["d"][0].as_py())


def test_two_types_of_the_context_are_refused() -> None:
    """The context is one input: a SQL step's `now` (DuckDB's, with a zone)
    beside Ibis's (without) is refused."""
    t = ibis.table({"id": "int64"}, name="orders")
    step = sv.sql("select id, now() as at from orders", semantics="duckdb", tables={"orders": t})
    with pytest.raises(Unsupported, match="at two types"):
        _context.of_ibis(step.mutate(x=ibis.now()), "duckdb")


def _surfaces() -> dict[str, tuple[Any, Any]]:
    """Each installed engine's SQL surface, with the module that defines it."""
    from importlib import import_module
    from importlib.util import find_spec

    from sverify_duckdb import sql as duckdb_sql

    found: dict[str, tuple[Any, Any]] = {"duckdb": (duckdb_sql.DUCKDB_SQL, duckdb_sql)}
    if find_spec("sverify_spark") is not None:
        spark_sql = import_module("sverify_spark.sql")
        found["spark"] = (spark_sql.spark_sql(), spark_sql)
    if find_spec("sverify_snowflake") is not None:
        snowflake_sql = import_module("sverify_snowflake.sql")
        found["snowflake"] = (snowflake_sql.snowflake_sql(), snowflake_sql)
    return found


@pytest.mark.parametrize("order", [("lake", "abc", "spark"), ("spark", "abc", "lake")])
def test_another_engine_on_sparks_module_decides_nothing_about_spark(order, monkeypatch):
    """Ruling 583: `ibis.now()` on a PySpark table is Spark's to answer, in any
    order the engines are registered in, though each of the others runs on `pyspark`
    too and has a profile whose checker is missing."""
    spark = _plugins.need("spark")
    assert spark is not None and spark.profile is not None
    records = {
        e: spark
        if e == "spark"
        else _plugins.EnginePlugin(engine=e, profile=spark.profile, runner=spark.runner)
        for e in order
    }
    monkeypatch.setattr(_engines, "plugins", lambda: records)
    assert _engines._derived()["BACKENDS"]["pyspark"] == "spark"
    del records["spark"]
    assert _engines._derived()["BACKENDS"]["pyspark"] == "abc"

    records["spark"] = spark
    asked = []
    monkeypatch.setattr(_engines, "BACKENDS", _engines._derived()["BACKENDS"], raising=False)
    monkeypatch.setattr(_context, "_backend", lambda expr: "pyspark")
    monkeypatch.setattr(
        _checker,
        "engine_entry",
        lambda p: asked.append(p.engine) or _checker.EngineEntry(context_fact="spark-now"),
    )
    assert set(_context._clock(ibis.table({"a": "int64"}, name="t"), [], "portable")) == {
        "now",
        "today",
    }
    assert asked == ["spark"]


@needs_repo
def test_each_context_fact_is_its_surface_s() -> None:
    """K4: an engine reads the context with a fact, named once in its
    profile (`_checker.EngineEntry.context_fact`). Its SQL surface reads the context
    exactly where the profile names one, and cites that fact."""
    import inspect

    from sverify import _plugins

    surfaces = _surfaces()
    reads_sql = {e: p for e, p in _plugins.plugins().items() if p.sql is not None}
    entries = {e: _checker.engine_entry(p) for e, p in reads_sql.items()}
    assert set(surfaces) >= {e for e, entry in entries.items() if entry.context_fact}
    for engine, (surface, module) in surfaces.items():
        fact = entries[engine].context_fact
        if engine == "snowflake":
            # It keeps no such files here; its module cites the entry by its id, which
            # `engine_entry` leaves empty where Snowflake's checker isn't built.
            assert surface.context is not None
            assert (entries[engine].context_fact or "sf-ev-009") in inspect.getsource(module)
            continue
        assert (surface.context is not None) == bool(fact), engine
        if fact:
            assert (ROOT / "engines" / engine / "facts" / f"{fact}.json").is_file(), fact
            assert fact in inspect.getsource(module), (engine, fact)
    refused = _checker.engine_entry(_plugins.plugins()["polars"]).context_refused
    assert (ROOT / "engines" / "polars" / "facts" / f"{refused}.json").is_file(), refused


CALLS = [pytest.param(ibis.now, "now", id="now"), pytest.param(ibis.today, "today", id="today")]


@pytest.mark.parametrize(("call", "column"), CALLS)
def test_sql_over_an_ibis_input_reads_the_context(call: Any, column: str) -> None:
    """#3254: a SQL model over an Ibis table that calls it is checked and
    verified like the table alone."""
    t = ibis.table({"id": "int64"}, name="orders")
    expr = sv.sql("select id, x from o", tables={"o": t.select("id", x=call())})
    report = sv.verify(expr, requires=KEYED, ensures=[sv.unique("id"), _.x.notnull()])
    assert all(e.proved for e in report.ensures)
    assert report._context is not None and column in report._context.names


@pytest.mark.parametrize(("call", "column"), CALLS)
def test_an_ibis_view_reading_the_context_recomputes_every_refresh(call: Any, column: str) -> None:
    """#3254: an Ibis view recomputes and says why, as a SQL view does (K6)."""
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    orders = con.table("orders")
    view = Pipeline(con).view("v", orders.select("id", at=call()))
    assert view.strategy == "recompute and diff"
    assert view.cause is not None and "CURRENT_TIMESTAMP" in view.cause
    view.pipeline.apply({"orders": Changes(inserts=[(2,)])})
    assert len(view.rows()) == 2
    assert "bound to " in (view.cause or "") and f"{column} = " in (view.cause or "")


def test_an_ibis_views_plan_reads_the_context() -> None:
    """#3254: the view's plan is the one `verify` checks, with the context
    among its inputs."""
    from sverify.engine import read_tables

    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    view = Pipeline(con).view("v", con.table("orders").select("id", at=ibis.now()))
    assert set(read_tables(json.loads(view.plan))) == {"orders", "sverify_context"}


def test_a_run_without_the_context_bound_is_refused() -> None:
    """#3254: an engine run of a plan that reads the context, with nothing
    bound, says so instead of failing on a missing table."""
    from sverify.engines import run

    report = _verify("select id, now() as at from orders", [])
    con = sv.connect()
    con.put("orders", pa.table({"id": pa.array([1], pa.int64())}))
    with pytest.raises(ValueError, match="nothing binds it"):
        run(con, report.internal_plan or "")


@pytest.mark.parametrize(("call", "column"), CALLS)
def test_plan_json_of_ibis_reads_the_context(call: Any, column: str) -> None:
    """#3254: `plan_json` gives the plan `verify` checks, with the context
    among its inputs."""
    from sverify.engine import plan_json_over, read_tables

    t = ibis.table({"id": "int64"}, name="orders")
    plan = json.loads(plan_json_over({}, t.select("id", x=call())))
    assert set(read_tables(plan)) == {"orders", "sverify_context"}
    assert f'"{column}"' in json.dumps(plan)


def test_plan_json_under_polars_stays_refused() -> None:
    """#3254: an engine without a one-value fact refuses it in `plan_json` too."""
    from sverify.engine import plan_json_over

    t = ibis.table({"id": "int64"}, name="orders")
    with pytest.raises(Unsupported, match="polars-current-timestamp-per-query"):
        plan_json_over({}, t.select("id", x=ibis.now()), "polars")


def test_sql_over_a_polars_input_is_refused_at_the_step() -> None:
    """#3254: the `sv.sql` step plans under its own semantics, so an input bound
    to Polars that calls `now()` is refused there, citing the fact, not only
    later at `verify`."""
    pl = pytest.importorskip("polars")
    con = ibis.polars.connect()
    con.create_table("orders", pl.DataFrame({"id": [1]}))
    t = con.table("orders")
    with pytest.raises(Unsupported, match="polars-current-timestamp-per-query"):
        sv.sql("select id, x from o", tables={"o": t.select("id", x=ibis.now())})


def test_the_producer_alone_still_refuses_it() -> None:
    """#3254: the producer below the context (`to_substrait`) refuses
    `now()`; the paths that read the context rewrite it first."""
    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table({"id": "int64"}, name="orders")
    with pytest.raises(Unsupported, match="pass the time in"):
        to_substrait_json(t.select("id", x=ibis.now()))


def test_a_condition_on_the_clock_is_never_suggested_in_the_parameter_form():
    """Ruling 436, V1: a condition on the context that reads no parameter is on
    the clock, which no contract can state yet (K7). Its suggestion names the
    fixes that exist, never a `requires={param: ...}` nothing accepts."""
    stated = _context.where(_context.CONTEXT, "`(_.now < 10)`")
    assert stated == _context.ON_CLOCK
    assert "requires=" not in stated
    assert _context.where(_context.CONTEXT, "`(_.param1 < 10)`").startswith(
        "requires={param1: [(_ < 10)]}"
    )
    mixed = _context.where(_context.CONTEXT, "`(_.now < 10)`, `(_.param1 < 10)`")
    assert mixed.startswith("requires={param1: [(_ < 10)]}")
    assert mixed.endswith(f"on the clock, {_context.ON_CLOCK}")
    both = _context.where(_context.CONTEXT, "`(_.now < _.param1)`")
    assert both == _context.ON_CLOCK


#: Clock arithmetic, with the verdict under the clock's range (ruling 448,
#: C7, amendment A) and whether the inference still gives a need on the
#: clock (ruling 436, V1). Before the range, the two `today` day counts and
#: the month of `now - 1 hour` were unproved with a need on the clock
#: (probes at #4108's head); 10**7 days still leave the reference's dates
#: from 2999. A timestamp moved by an interval raises only past 64 bits, so
#: the `now` sums stay proved; the calendar is what needs the range.
CLOCK_ARITHMETIC = {
    "today plus": (lambda t: t.select(x=ibis.today() + ibis.interval(days=10**6)), "proved", False),
    "today minus": (lambda t: t.select(x=ibis.today() + ibis.interval(days=-7)), "proved", False),
    "today far": (lambda t: t.select(x=ibis.today() + ibis.interval(days=10**7)), "unproved", True),
    "now times a column": (
        lambda t: t.select(x=ibis.now().epoch_seconds() * t.qty),
        "unproved",
        False,
    ),
    "now plus": (
        lambda t: t.select(x=ibis.now() + ibis.interval(seconds=10**12)),
        "proved",
        False,
    ),
    "now minus": (lambda t: t.select(x=ibis.now() + ibis.interval(hours=-1)), "proved", False),
    "month of now minus": (
        lambda t: t.select(x=(ibis.now() + ibis.interval(hours=-1)).month()),
        "proved",
        False,
    ),
}


@pytest.mark.parametrize("case", CLOCK_ARITHMETIC)
def test_arithmetic_on_the_clock_asks_for_no_condition_a_contract_cannot_state(case):
    """Ruling 436, V1, and ruling 448, C7: each expression's verdict under the
    clock's range; a need on the clock says no contract can state it and
    names the fixes, and the report suggests no `requires` for the context."""
    build, verdict, on_the_clock = CLOCK_ARITHMETIC[case]
    t = ibis.table({"qty": "int64"}, name="t")
    report = sv.verify(build(t), on_inferred="error")
    assert report.verdict.value == verdict
    on_clock = [n for n in report.needs if n.table == _context.CONTEXT]
    assert bool(on_clock) == on_the_clock
    assert all(n.column in _context.CLOCK and _context.ON_CLOCK in n.text for n in on_clock)
    assert _context.CONTEXT not in report.suggested_requires


def test_a_day_count_from_data_needs_only_an_ordinary_bound():
    """Ruling 448, C7: with the clock's range, `today() + qty` days is proved
    for a century of days either way; before, only 0 was safe for every
    clock (#4109)."""
    t = ibis.table({"qty": "int64"}, name="t")
    expr = t.select(x=ibis.today() + t.qty.as_interval("D"))
    report = sv.verify(expr, requires={"t": [_.qty.between(-36_500, 36_500)]})
    assert report.verdict == sv.Verdict.PROVED


def test_the_clocks_range_is_listed_and_a_run_outside_it_raises(monkeypatch):
    """Ruling 448, C2 and C4: the range is a condition on the context, listed
    under `sverify_context`, and a run whose clock is outside it raises
    `PreconditionError` before anything runs."""
    from sverify.errors import PreconditionError

    con = sv.connect()
    con.put("t", pa.table({"id": [1]}))
    t = con.table("t")
    report = sv.verify(t.select("id", d=ibis.today() + ibis.interval(days=-7)))
    assert report.verdict == sv.Verdict.PROVED
    assert report.requires[_context.CONTEXT] == [
        "now >= TIMESTAMP '1900-01-01' AND now < TIMESTAMP '3000-01-01'",
        "today >= DATE '1900-01-01' AND today < DATE '3000-01-01'",
    ]
    assert _context.CONTEXT not in report.suggested_requires
    assert report.run(con).num_rows == 1
    real = _context.bind
    past = dt.datetime(1850, 1, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(
        _context, "bind", lambda schema, at=None, params=None: real(schema, past, params)
    )
    with pytest.raises(PreconditionError, match=r"the run's clock, .*1850-01-01.* breaks now >="):
        report.run(con)


def test_a_restarted_job_binds_the_context_again(tmp_path) -> None:
    """#4300: a restart with the sources unchanged must not resume the rows of
    the last run's binding; it computes them under its own (D80)."""
    from deltalake import write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    src, out = str(tmp_path / "orders"), str(tmp_path / "stamped")
    write_deltalake(src, pa.table({"id": pa.array([1], pa.int64())}))

    @sv.transform()
    def stamped(orders):
        return orders.mutate(at=ibis.now())

    def job():
        return DeltaSource(src, name="orders").pipe(stamped).write(DeltaSink(out))

    job().refresh()
    (first,) = DeltaSource(out).snapshot().table.column("at").to_pylist()
    entry = job().refresh()["stamped"]
    (second,) = DeltaSource(out).snapshot().table.column("at").to_pylist()
    assert second > first
    assert entry.started is not None and "context" in entry.started


def test_a_node_over_a_clock_reading_sql_step_writes_sql_that_binds_the_context():
    """#4501 (Z28): the node's SQL reads `sverify_context`, which the report
    binds to the engine's own `CURRENT_DATE`; it runs on the source alone."""
    import duckdb

    from sverify.io import StaticSource

    t = pa.table({"x": [1.5, 2.0]})
    node = StaticSource(t, name="t").pipe(sv.sql("SELECT CURRENT_DATE AS d FROM t"))
    con = duckdb.connect()
    con.register("t", t)
    got = con.sql(node.to_sql("duckdb")).fetchall()
    today = con.sql("SELECT CURRENT_DATE").fetchall()[0][0]
    assert got == [(today,), (today,)]


def test_a_node_writes_its_report_s_sql():
    """#4501 (Z29): under semantics="duckdb" a double overflows to DuckDB's
    infinity, as the report's SQL gives it, not to a refusal."""
    import duckdb

    from sverify.io import StaticSource

    @sv.transform(semantics="duckdb")
    def big(t):
        return t.mutate(y=t.x * 1e308)

    t = pa.table({"x": [2.0, 4.0]})
    node = StaticSource(t, name="t").pipe(big)
    assert node.report is not None
    sql = node.to_sql("duckdb")
    assert sql == node.report.to_sql("duckdb")
    con = duckdb.connect()
    con.register("t", t)
    assert [y for _, y in con.sql(sql).fetchall()] == [float("inf")] * 2
