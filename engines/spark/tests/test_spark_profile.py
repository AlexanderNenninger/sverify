"""Spark as a profile (#739): `Profile.spark.table` and its shims
(`SubstraitLean/EngineTables.lean`, `Spark/Shims.lean`), `semantics="spark"`,
the routes to Spark, and the settings and version a run checks.

Lean proves each shim against a model of Spark from its facts
(`engines/spark/facts/`) and `Rel.spark_sound`: Spark under ANSI, as
`sverify_spark.dialect` writes it, gives `Rel.eval`'s rows for a verified plan.
That Spark computes as the model says is the trusted part; the tests marked
`backend("spark")` run it on a local session, against Python's exact
arithmetic.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import warnings

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable
from hypothesis import given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _pipelines import make_orders, paid
from _repo import needs_repo
from sverify import _engine_settings, routes
from sverify.routes import EngineSettingsError, EngineVersionError, EngineVersionWarning
from sverify_spark.dialect import EXCLUDED_RULES, INFERRED_FILTERS, SPARK_CONF

MIN, MAX = -(2**63), 2**63 - 1
SCHEMA = ibis.schema({"k": "string", "i": "int64", "x": "float64"})


def _rows(spark: dict) -> dict:
    return {(r["group"], r["option"]): r for r in spark}


@pytest.fixture(scope="module")
def tables() -> dict:
    return routes._options_json()


@pytest.fixture(scope="module")
def report() -> sv.Report:
    """A group-by verified with `semantics="spark"`: the portable route's report,
    with the verdict under Spark's own profile as `meaning` (#2545)."""
    con = sv.connect()
    con.create("t", SCHEMA, [])
    t = con.table("t")
    r = sv.verify(
        t.group_by("k").aggregate(s=t.i.sum(), m=t.x.max(), n=t.i.count()),
        requires={"t": [_.i.between(-(10**15), 10**15)]},
        ensures=[_.n >= 0],
        semantics="spark",
    )
    assert r.verdict == sv.Verdict.PROVED_WITH_CHECKS and r.semantics == "portable", str(r)
    assert r.meaning is not None and r.meaning.semantics == "spark"
    return r


# -- the tables, without a JVM -------------------------------------------------------

#: The tests without a JVM stay in `core`, so `poe test` runs them.
pytestmark = pytest.mark.backend("core")


def test_the_profile_is_the_checkers(tables: dict) -> None:
    prof = tables["profiles"]["spark"]
    assert prof["engine"] == "spark" and prof["versions"] == ["4.3.0"]
    assert routes.profiles()["spark"].versions == ("4.3.0",)
    rows = _rows(tables["choices"]["spark"])
    # Spark's own choices, from its facts.
    assert rows[(None, "null_order")]["choice"]["default"] == ["NULLS_FIRST"]
    assert rows[(None, "avg_int_result")]["choice"]["behaviours"] == ["FP64"]
    assert rows[(None, "sum_order")]["choice"]["behaviours"] == ["ANY"]
    # Spark's shims; the ones proved in Lean are below.
    shims = {r["shim"]: r for r in rows.values() if r.get("shim")}
    assert set(shims) == {
        "int_sum_decimal",
        "int_avg_decimal",
        "null_order",
        "sort on the keys",
        "decimal_negate_sub",
        "decimal_cast",
        "quantile_guard",
        # `first` and `last` without NULLs (D78), tracked until #2902 (ruling 348).
        "agg_nulls",
        "collect_nulls_empty",
        # The writer's own sort in an ordered `first`, `last` and `array_agg`: a named
        # exception, tested and not proved (#2824).
        "writer_sort",
        # Integer `power` and `log(b, x)` outside their domains, tested and tracked by #2544.
        "integer power as checked products",
        "log(b, x) domain guard",
    }
    # A shim Polars writes the same way cites the shared lemma (`Shims.lean`).
    proofs = {
        "int_sum_decimal": "Shim.sum_empty_null",
        "int_avg_decimal": "Shim.avg_trunc",
        "null_order": "Shim.null_order",
        "decimal_negate_sub": "Spark.decimal_negate_sub",
        "collect_nulls_empty": "Rel.AllowedI.aggShims",
    }
    for name, thm in proofs.items():
        assert shims[name]["evidence"] == "proved"
        assert shims[name]["theorem"] == thm
    # The continuous quantile's neighbours are the writer's own: tested (#2824).
    assert shims["quantile_guard"]["evidence"] == "tested"
    assert rows[(None, "overflow")]["theorem"] == "Rel.spark_sound"


def test_semantics_spark_reaches_spark_as_the_reference_does(report: sv.Report) -> None:
    # The reference's report reaches Spark through its translation and shims
    # (`Engine.spark_sound`) until a report under Spark's profile (#1288).
    route = routes.choose(report, "spark")
    assert (route.taken, route.cls) == ("translated", "shim"), route


def test_a_shift_with_its_count_in_range_is_checkable_under_spark() -> None:
    """Spark's `<<` takes the count modulo 64 where the reference raises outside
    0 to 63. Spark's profile keeps the reference's value there, an input the
    lowering never reaches (`Spark.shiftExcepted`, ruling 414), so a shift whose
    count is proved in range stays checkable under `semantics="spark"`."""
    con = sv.connect()
    con.create("t", ibis.schema({"i": "int64", "c": "int64"}), [])
    t = con.table("t")
    r = sv.verify(
        t.select(y=t.i << t.c),
        requires={"t": [_.i.between(-100, 100), _.c.between(0, 8)]},
        semantics="spark",
    )
    assert r.meaning is not None and r.meaning.semantics == "spark", str(r)
    assert r.meaning.verdict != sv.Verdict.UNPROVED, str(r.meaning)


def test_the_reference_reaches_spark_with_its_shims() -> None:
    con = sv.connect()
    con.create("t", SCHEMA, [])
    t = con.table("t")
    r = sv.verify(
        t.group_by("k").aggregate(s=t.i.sum(), m=t.x.max()),
        requires={"t": [_.i.between(-100, 100)]},
    )
    route = routes.choose(r, "spark")
    assert (route.taken, route.cls) == ("translated", "shim"), route
    assert any("int_sum_decimal" in s for s in route.shims)


@needs_repo
def test_an_integer_sum_no_overflow_reaches_keeps_its_written_shim() -> None:
    """Spark's writer sums every integer `SUM` over `DECIMAL(38,0)`. On TPC-H Q12 the
    analysis shows no overflow reached, but the run still goes through that shim, so
    the row stays in the class and the verdict lists it as unreached but written
    (#4930, ruling 511 A3, A4, A9)."""
    from sverify_dev import catalogue

    schemas = catalogue.load_schemas()
    (q,) = [q for q in catalogue.load_queries() if q.id == "tpch-q12"]
    requires, ensures = catalogue.contract(q, schemas, "native")
    query = catalogue.build(q, schemas, "native")
    inputs = catalogue.tables(schemas, q.dataset, "native") if isinstance(query, str) else None
    r = sv.verify(query, requires=requires, ensures=ensures, tables=inputs)
    route = routes.choose(r, "spark")
    assert (route.taken, route.cls) == ("translated", "shim"), route
    assert any("int_sum_decimal" in s for s in route.shims), route
    v = routes.verdict(r, "spark")
    assert v is not None
    assert {
        "group": "agg.isum",
        "option": "overflow",
        "basis": "unreached: issue",
        "kept": "shim written: int_sum_decimal",
    } in v["unreached"], v["unreached"]


def test_a_session_without_ansi_is_refused(report: sv.Report) -> None:
    values = dict(SPARK_CONF)
    assert _engine_settings.differences("spark", values) == []
    values["spark.sql.ansi.enabled"] = "false"
    with pytest.raises(EngineSettingsError, match="spark.sql.ansi.enabled.*spark.conf.set"):
        routes.check_settings("spark", values, report._depends)


def test_a_session_that_substitutes_variables_is_refused(report: sv.Report) -> None:
    """With `spark.sql.variable.substitute` on, Spark rewrites `${name}` in a
    string literal of the written SQL (#4492, Y17)."""
    values = {**SPARK_CONF, "spark.sql.variable.substitute": "true"}
    with pytest.raises(EngineSettingsError, match="spark.sql.variable.substitute"):
        routes.check_settings("spark", values, report._depends)


def test_a_literal_naming_a_setting_is_kept(spark) -> None:
    """sverify's session leaves `${…}` in a string literal as it is."""
    from sverify.engine import plan_json, run_plan, written_plan

    con = sv.connect()
    con.create("t", ibis.schema({"i": "int64"}), [(1,)])
    t = con.table("t")
    text = "${spark.sql.session.timeZone}"
    plan = written_plan(plan_json(con, t.mutate(s=ibis.literal(text))))
    assert run_plan(con, plan, spark).column("s").to_pylist() == [text]


def test_a_legacy_setting_refuses_only_the_plans_it_changes() -> None:
    values = {**SPARK_CONF, "spark.sql.legacy.statisticalAggregate": "true"}
    with pytest.warns(routes.EngineSettingsWarning, match="does not rely on it"):
        routes.check_settings("spark", values, [{"group": None, "option": "overflow"}])
    with pytest.raises(EngineSettingsError, match="statisticalAggregate"):
        routes.check_settings("spark", values, [{"group": "agg.var", "option": "stat_degenerate"}])


class _Conf:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)


class _Session:
    def __init__(self, values: dict[str, str]) -> None:
        self.conf = _Conf(values)


def test_sverifys_session_is_read_back() -> None:
    """#1130: the session sverify starts is read back against `SPARK_CONF`;
    one that did not take a setting (an older session `getOrCreate` handed
    back) is refused."""
    from sverify_spark.engine import check_pinned

    check_pinned(_Session({k: v.upper() for k, v in SPARK_CONF.items()}))
    with pytest.raises(EngineSettingsError, match="spark.sql.ansi.enabled is 'false'"):
        check_pinned(_Session({**SPARK_CONF, "spark.sql.ansi.enabled": "false"}))
    unset = {k: v for k, v in SPARK_CONF.items() if k != "spark.sql.session.timeZone"}
    with pytest.raises(EngineSettingsError, match="timeZone is None"):
        check_pinned(_Session(unset))


def test_another_spark_version() -> None:
    """D70: an unprobed 4.3 patch warns; another minor or major is refused."""
    with pytest.warns(EngineVersionWarning):
        routes.check_version("spark", "4.3.9")
    for v in ("4.2.0", "4.4.0", "3.5.4"):
        with pytest.raises(
            EngineVersionError,
            match=r"probed at 4\.3\.0: install a version of spark in >=4\.3\.0,<4\.4",
        ):
            routes.check_version("spark", v)


def test_semantics_is_checked() -> None:
    with pytest.raises(ValueError, match="'spark'"):
        sv.verify(ibis.table(SCHEMA, name="t"), semantics="sparkk")  # type: ignore[arg-type]


# -- on Spark ---------------------------------------------------------------------


@pytest.mark.backend("spark")
def test_native_run(spark, report: sv.Report) -> None:
    con = sv.connect()
    con.create(
        "t", SCHEMA, [("a", 1, 1.5), ("a", 4, -0.0), ("b", -7, None), ("b", 3, float("nan"))]
    )
    out = report.run(con, "spark")
    assert report.routes["spark"].taken == "translated"
    got = {r["k"]: (r["s"], r["m"], r["n"]) for r in out.to_pylist()}
    # NaN is the greatest double (spark-nan-order).
    assert got.pop("b")[::2] == (-4, 2) and got == {"a": (5, 1.5, 2)}
    m = [r["m"] for r in out.to_pylist() if r["k"] == "b"][0]
    assert m is not None and math.isnan(m)


@pytest.mark.backend("spark")
@settings(max_examples=15, deadline=None)
@given(
    xs=st.lists(
        st.one_of(st.integers(MIN, MAX), st.sampled_from([MIN, MAX, -1, 0, 1])),
        min_size=1,
        max_size=12,
    )
)
def test_int_sum_decimal_is_the_exact_sum(spark, xs: list[int]) -> None:
    """The trusted part of the `int_sum_decimal` shim (`Shim.sum_empty_null`):
    Spark's `DECIMAL(38,0)` `SUM` of 64-bit values is the exact total, in any
    order, where a `BIGINT` one raises on a partial sum (spark-sum-int)."""
    from sverify_spark import engine as spark_engine

    spark_engine.put_tables({"xs": pa.table({"x": pa.array(xs, pa.int64())})}, spark)
    total = spark.sql("SELECT SUM(CAST(x AS DECIMAL(38,0))) AS s FROM xs").collect()[0]["s"]
    assert int(total) == sum(xs)


@pytest.mark.backend("spark")
def test_refresh_on_spark(spark, tmp_path) -> None:
    @sv.transform(
        requires={"t": [_.amount >= 0, _.amount < 1_000_000_000]},
        ensures=[_.total >= 0],
    )
    def totals(t):
        return t.group_by("customer").aggregate(total=t.amount.sum())

    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7), (3, "bob", 2)])
    node = totals(paid(orders)).write(sv.io.DeltaSink(str(tmp_path / "totals")))
    out = node.refresh(engine="spark")
    route = out["totals"].route
    assert route is not None and (route.taken, route.engine) == ("translated", "spark")
    rows = DeltaTable(str(tmp_path / "totals")).to_pyarrow_table().to_pylist()
    assert sorted((r["customer"], r["total"]) for r in rows) == [("ada", 12), ("bob", 2)]


@pytest.mark.backend("spark")
def test_a_spark_node_keeps_its_view_in_the_spark_store(spark, tmp_path) -> None:
    """A node refreshed on Spark keeps its view's state in Spark's store from
    the first state on, not in DuckDB's, whose connection the stage reads its
    sources through (#1881)."""
    from sverify._scan import Resident
    from sverify_spark.store import SparkStore

    @sv.transform(requires={"t": [_.amount >= 0, _.amount < 1_000_000_000]})
    def totals(t):
        return t.group_by("customer").aggregate(total=t.amount.sum())

    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7), (3, "bob", 2)])
    node = totals(paid(orders))
    node.refresh(engine="spark")
    view = node._view()
    assert isinstance(view.store, SparkStore)
    assert not isinstance(view.state, Resident)
    assert sorted((r["customer"], r["total"]) for r in node.to_arrow().to_pylist()) == [
        ("ada", 12),
        ("bob", 2),
    ]


@pytest.mark.backend("spark")
def test_a_run_over_the_same_table_does_not_send_it_again(spark, monkeypatch) -> None:
    from sverify_spark import engine as spark_engine

    sent: list[str] = []
    create = spark.createDataFrame

    def counted(data, schema=None):
        sent.append(str(schema))
        return create(data, schema)

    monkeypatch.setattr(spark, "createDataFrame", counted)
    con = sv.connect()
    con.create("t", SCHEMA, [("a", 1, 1.0)])
    t = con.table("t")
    report = sv.verify(t.select("k", "i"))
    for _run in range(2):
        report.run(con, "spark")
    assert len(sent) == 1
    # A new table under the same name is sent again.
    con.create("t", SCHEMA, [("b", 2, 2.0)])
    assert report.run(con, "spark").to_pylist() == [{"k": "b", "i": 2}]
    assert len(sent) == 2
    assert spark_engine._VIEWS[spark]


#: A filter over a key of `t`, which Spark copies to `u` by default (#5151): over a join, and
#: over a `NOT IN` of a subquery, which reaches Spark as one.
COPIED = {
    "join": ("SELECT t.i FROM t JOIN u ON t.i = u.k WHERE t.i + t.i > 1", [1]),
    "not in": (
        "SELECT i FROM (SELECT i FROM t WHERE i NOT IN (SELECT k FROM u)) q WHERE i + i > 1",
        [5],
    ),
}


@pytest.fixture
def excluded(spark):
    """Sets the session's excluded rules, and puts them back."""
    before = spark.conf.get(EXCLUDED_RULES)
    yield lambda rules: spark.conf.set(EXCLUDED_RULES, rules)
    spark.conf.set(EXCLUDED_RULES, before)


@pytest.mark.parametrize("shape", COPIED)
def test_a_filter_stays_on_its_own_side_of_a_join(spark, excluded, shape) -> None:
    """`u.k + u.k` overflows on a row the query drops: the proved run returns its row, and Spark
    raises once the rule that copies the filter is back."""
    from sverify_spark.engine import _TOLD

    query, rows = COPIED[shape]
    types = {"t": {"i": "int64"}, "u": {"k": "int64"}}
    report = sv.verify(query, tables=types, requires={"t": ["i BETWEEN 0 AND 100"]})
    assert report.verdict is sv.Verdict.PROVED
    con = sv.connect()
    con.create("t", ibis.schema({"i": "int64"}), [(1,), (5,)])
    con.create("u", ibis.schema({"k": "int64"}), [(1,), (2**63 - 1,)])
    assert report.run(con, spark).column("i").to_pylist() == rows
    sql = re.sub(r"`([tu])`", r"`copied_\1`", report.to_sql("spark"))
    excluded("")
    _TOLD.discard(spark)
    # 0.12.1 warns, and runs as 0.12.0 did.
    with (
        pytest.warns(routes.EngineSettingsWarning, match="arithmetic overflow"),
        pytest.raises(Exception, match="ARITHMETIC_OVERFLOW"),
    ):
        report.run(con, spark)
    for name in ("t", "u"):
        table = con.get(name)
        spark.createDataFrame(table).createOrReplaceTempView(f"copied_{name}")
    with pytest.raises(Exception, match="ARITHMETIC_OVERFLOW"):
        spark.sql(sql).collect()


def test_a_callers_session_is_told_once_of_the_rule(spark, excluded) -> None:
    """The setting is a list (ruling 519 A3): a session without the rule in it is told once,
    whatever the filters of warnings, how to add it to the caller's others, and runs."""
    from sverify.engines import run
    from sverify_spark.engine import _TOLD, check_session

    con = sv.connect()
    con.create("t", ibis.schema({"i": "int64"}), [(1,)])
    plan = sv.verify("SELECT i FROM t", tables={"t": {"i": "int64"}}).internal_plan
    assert plan is not None
    other = "org.apache.spark.sql.catalyst.optimizer.ColumnPruning"
    excluded(other)
    _TOLD.discard(spark)
    with warnings.catch_warnings(record=True) as told:
        warnings.simplefilter("always")
        assert [run(con, plan, spark).num_rows for _ in range(2)] == [1, 1]
    (told,) = [w for w in told if w.category is routes.EngineSettingsWarning]
    line = re.search(r"Leave the rule out with `(.*)`", str(told.message))
    assert "ColumnPruning" in str(told.message) and line is not None
    exec(line[1], {"spark": spark})  # noqa: S102 - the line the message gives
    assert spark.conf.get(EXCLUDED_RULES) == f"{other},{INFERRED_FILTERS}"
    _TOLD.discard(spark)
    with warnings.catch_warnings():
        warnings.simplefilter("error", routes.EngineSettingsWarning)
        check_session(spark)


BY_NAME = """
import sys, warnings
import ibis
import sverify as sv
from pyspark.sql import SparkSession

KEY = "spark.sql.optimizer.excludedRules"
rules = sys.argv[1]
if rules != "none running":
    builder = SparkSession.builder.master("local[1]").config("spark.ui.enabled", "false")
    mine = builder.getOrCreate()
    if rules:
        mine.conf.set(KEY, rules)
con = sv.connect()
con.create("t", ibis.schema({"i": "int64"}), [(1,), (2,)])
report = sv.verify("SELECT i + 1 AS j FROM t WHERE i < 9", tables={"t": {"i": "int64"}})
with warnings.catch_warnings(record=True) as told:
    warnings.simplefilter("always")
    rows = [sorted(report.run(con, "spark").column("j").to_pylist()) for _ in range(2)]
count = sum(w.category.__name__ == "EngineSettingsWarning" for w in told)
print("RESULT", rows, count, SparkSession.builder.getOrCreate().conf.get(KEY, "unset"))
"""


@pytest.mark.parametrize(
    ("rules", "told", "after"),
    [
        ("org.apache.spark.sql.catalyst.optimizer.ColumnPruning", 1, None),
        ("", 1, "unset"),
        ("none running", 0, INFERRED_FILTERS),
    ],
    ids=["a list of its own", "no list", "sverify starts it"],
)
def test_a_run_by_name_leaves_a_running_sessions_rules(rules, told, after) -> None:
    """#5494: a run on `"spark"` takes the session the process has. Its list of excluded rules
    stays, with one warning; the session that sverify starts itself gets the rule."""
    done = subprocess.run(
        [sys.executable, "-c", BY_NAME, rules], capture_output=True, text=True, check=False
    )
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT")]
    assert result == [f"RESULT [[2, 3], [2, 3]] {told} {after or rules}"], done.stderr
