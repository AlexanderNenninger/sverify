"""The plan an engine runs (#1787, item 2): the checker's rewrite where every
gate passes (`Request.runPlanIn`, `SubstraitLean/RunPlan.lean`), the plan as
written otherwise, with the gate that kept it named (`Report._run_gate`).

Each fallback path has a test that asserts on its own gate. The rules are off
by default (`Rule.onByDefault`); these tests turn them on through
`sverify.contracts._RULES`, as the bench does.
"""

import datetime as dt
import json
import re
import subprocess
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import contracts, routes
from sverify._checker import _checker_file
from sverify.errors import PreconditionError, UnsupportedError
from sverify.report import _REWRITE_RULES
from sverify.sql import to_sql
from sverify_duckdb.dialect import DUCKDB

T = ibis.table({"id": "int64", "g": "int64", "a": "int64"}, name="t")
KEY = {"t": [sv.unique("id"), _.a >= 0, _.a <= 1000]}
DATA = pa.table({"id": [1, 2, 3, 4], "g": [1, 1, 2, 2], "a": [5, 6, 7, 8]})
DISTINCT = "DISTINCT on a key"


@pytest.fixture
def rules(monkeypatch):
    """Turn the named rules on for the checker's plan to run."""

    def on(*names: str) -> None:
        monkeypatch.setattr(contracts, "_RULES", list(names))

    return on


def con():
    c = sv.connect()
    c.put("t", DATA)
    return c


def sorted_rows(table: pa.Table) -> list:
    return sorted(table.to_pylist(), key=json.dumps)


def test_accepted_rewrite_runs_and_shrinks_the_sql(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._run_gate is None and report._run_plan is not None
    assert "GROUP BY" not in to_sql(report._run_plan, DUCKDB)
    rules()
    as_written = sv.verify(T.distinct(), requires=KEY)
    c = con()
    for engine in ["duckdb", "polars"]:
        assert sorted_rows(report.run(c, engine)) == sorted_rows(as_written.run(c, engine))
        assert engine not in report._run_gates


def test_rewrites_names_the_rules_and_the_gates(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report.rewrites.rules == ("distinct_key",)
    assert report.rewrites.gate is None and not report.rewrites.runs
    report.run(con(), "duckdb", check_requires=False)
    assert report.rewrites.runs == {"duckdb": "unchecked"}
    rules()
    plain = sv.verify(T.distinct(), requires=KEY)
    assert plain.rewrites.gate == "no_rewrite"


def test_an_unchecked_run_runs_the_plan_as_written(rules):
    # Every rewrite rests on the preconditions: a run that does not check
    # them on its data runs what the user wrote (ruling 150, C1).
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._run_plan is not None
    out = report.run(con(), "duckdb", check_requires=False)
    assert out.num_rows == DATA.num_rows
    assert report._run_gates["duckdb"] == "unchecked"
    assert report._run_gate is None


def test_to_sql_writes_the_plan_as_written(rules):
    # Nothing checks the data of whoever runs the SQL (ruling 150, C1).
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._run_plan is not None
    assert "GROUP BY" in report.to_sql()
    assert report._run_gates["to_sql"] == "unchecked"
    # An explicit opt-in, for data known to meet the preconditions.
    assert "GROUP BY" not in report.to_sql(optimize=True)
    assert "to_sql" not in report._run_gates


def test_optimized_sql_names_the_preconditions_its_rewrite_reads(rules):
    """Ruling 322: the rewritten SQL starts with a comment naming the preconditions
    the rewrite reads, in `requires`' terms: DISTINCT on a key reads the key, not
    `a`'s range. Those alone give the checker the same rewrite."""
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    lines = report.to_sql(optimize=True).splitlines()
    assert lines[0].startswith("-- sverify rewrote this query")
    named = [x.removeprefix("--   ") for x in lines[1:] if x.startswith("--   ")]
    assert named == ["t: unique(id)"]
    alone = sv.verify(T.distinct(), requires={"t": [sv.unique("id")]})
    assert alone._run_plan == report._run_plan
    # The plan as written, and a rewrite that reads nothing, carry no comment.
    assert not report.to_sql().startswith("--")
    rules()
    assert not sv.verify(T.distinct(), requires=KEY).to_sql(optimize=True).startswith("--")


def test_the_preconditions_a_rewrite_reads_cost_one_checker_call(rules, monkeypatch):
    """#3603: the checker drops the entries in turn on the request parsed once, so
    naming what the rewrite reads costs one call, not one per precondition."""
    from sverify import report as report_module

    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    real = report_module.run_checker
    calls: list[tuple[str, ...]] = []

    def counted(args: tuple[str, ...], stdin: str) -> tuple[int, str, str]:
        calls.append(args)
        return real(args, stdin)

    monkeypatch.setattr(report_module, "run_checker", counted)
    assert report.to_sql(optimize=True).splitlines()[1] == "--   t: unique(id)"
    assert calls == [("--contract",)]


def test_optimize_false_runs_the_plan_as_written(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report.run(con(), "duckdb", optimize=False).num_rows == DATA.num_rows
    assert report._run_gates["duckdb"] == "optimize"
    # An unchecked run already ran the plan as written: its reason stays.
    report.run(con(), "duckdb", check_requires=False, optimize=False)
    assert report._run_gates["duckdb"] == "unchecked"


def test_rule_off_keeps_the_plan_as_written(rules):
    rules()
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._optimized_rules == ["distinct_key"] and report.rewrites.rules == ()
    assert report._run_plan is None and report._run_gate == "no_rewrite"


def test_another_profile_keeps_the_plan_as_written(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY, semantics="duckdb")
    assert report._run_gate == "profile"


def test_a_sequence_without_an_order_by_keeps_the_plan_as_written(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY, ensures=[sv.equivalent(rows="sequence")])
    assert report._run_gate == "rows"


def test_a_sequence_under_an_order_by_takes_the_rewrite(rules):
    rules(DISTINCT)
    report = sv.verify(
        T.distinct().order_by("id"), requires=KEY, ensures=[sv.equivalent(rows="sequence")]
    )
    assert report._run_gate is None and report._run_plan is not None
    assert report.run(con()).column("id").to_pylist() == [1, 2, 3, 4]


DOUBLES = {n: ibis.table({"x": "!float64"}, name=n) for n in ("a", "b")}
IN_RANGE = {n: ["x >= 0", "x <= 100"] for n in DOUBLES}
#: Doubles compared exactly, so that no `near` gate keeps the plan as written.
EXACT = [sv.equivalent(floats="exact")]


def test_a_ruled_out_union_branch_keeps_the_other_branchs_doubles():
    # The filter the contract rules out keeps its input, so its column stays a
    # double, `/` reads back as a double division and the run gives the plan's
    # 1.5, not an integer division's (#4260).
    report = sv.verify(
        "SELECT x / 2 AS s FROM (SELECT x FROM a WHERE x < 0 UNION ALL SELECT x FROM b)",
        tables=DOUBLES,
        requires=IN_RANGE,
        ensures=EXACT,
    )
    assert report._run_gate is None and report.rewrites.rules == ("filter_ruled_out",)
    c = sv.connect()
    c.put("a", pa.table({"x": [2.5]}))
    c.put("b", pa.table({"x": [3.0]}))
    assert report.run(c).to_pylist() == [{"s": 1.5}]


def test_a_ruled_out_filter_keeps_its_column_types():
    # An empty VALUES in its place had BIGINT columns: a text column came back as
    # one, and a CASE of text and a cast to text stopped the run (#5339).
    report = sv.verify(
        "SELECT x / 2 AS s FROM a WHERE x < 0",
        tables={"a": DOUBLES["a"]},
        requires={"a": IN_RANGE["a"]},
        ensures=EXACT,
    )
    assert report._run_gate is None and report.rewrites.rules == ("filter_ruled_out",)
    text = {"t": {"s": "string", "i": "int64"}}
    c = sv.connect()
    c.put("a", pa.table({"x": [2.5]}))
    c.put("t", pa.table({"s": ["x"], "i": [1]}))
    assert report.run(c).schema.types == [pa.float64()]
    for query in (
        "SELECT s FROM t WHERE FALSE",
        "SELECT s FROM t WHERE 1 = 2",
        "SELECT coalesce(s, i::VARCHAR) AS s FROM t WHERE FALSE",
        "SELECT s FROM t WHERE i > 1 AND i < 1",
        "SELECT t.s FROM t, t AS u WHERE FALSE",
        "SELECT t.s FROM t JOIN t AS u ON FALSE",
    ):
        out = sv.verify(query, tables=text).run(c)
        assert out.num_rows == 0 and out.schema.types == [pa.string()], query


#: A column of each type a table may have, and its Ibis type.
TYPED: dict[str, pa.Array] = {
    "int8": pa.array([1], pa.int8()),
    "int16": pa.array([1], pa.int16()),
    "int32": pa.array([1], pa.int32()),
    "int64": pa.array([1], pa.int64()),
    "float32": pa.array([1.5], pa.float32()),
    "float64": pa.array([1.5]),
    "decimal(10, 2)": pa.array([Decimal("1.50")], pa.decimal128(10, 2)),
    "string": pa.array(["x"]),
    "boolean": pa.array([True]),
    "date": pa.array([dt.date(2024, 1, 1)]),
    "timestamp(6)": pa.array([dt.datetime(2024, 1, 1)], pa.timestamp("us")),
    "timestamp('UTC', 6)": pa.array([dt.datetime(2024, 1, 1)], pa.timestamp("us", tz="UTC")),
    "time": pa.array([dt.time(1)], pa.time64("us")),
    "array<int64>": pa.array([[1]], pa.list_(pa.int64())),
    "array<string>": pa.array([["x"]], pa.list_(pa.string())),
    "binary": pa.array([b"x"]),
}


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_an_empty_result_has_the_types_of_the_rows_it_could_have(engine):
    """`WHERE FALSE` gave text, decimal, boolean, date, time and list columns as
    BIGINT on every engine (#5339). A filter the precondition rules out did too."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    for ty, column in TYPED.items():
        c = sv.connect()
        c.put("t", pa.table({"c": column, "k": [1]}))
        tables = {"t": {"c": ty, "k": "int64"}}
        want = sv.verify("SELECT * FROM t", tables=tables).run(c, engine).schema.types
        for where, requires in (("FALSE", {}), ("k < 0", {"t": [_.k >= 0]})):
            query = f"SELECT * FROM t WHERE {where}"
            out = sv.verify(query, tables=tables, requires=requires).run(c, engine)
            assert out.num_rows == 0 and out.schema.types == want, (ty, where)


def test_an_issue_in_the_rewrite_keeps_the_plan_as_written(rules):
    # The SUM may overflow in both plans: an assumed issue the rewrite keeps.
    rules(DISTINCT)
    report = sv.verify(
        (d := T.distinct()).aggregate(s=d.a.sum()), requires={"t": [sv.unique("id")]}
    )
    assert "distinct_key" in report._optimized_rules and report.rewrites.rules == ()
    assert report._run_gate == "issues"


def test_an_issue_the_rewrite_drops_keeps_the_plan_as_written():
    # The right input's SUM may overflow, an assumed issue, and no column of it
    # is used: the default rule drops the join, and with it the raise. The
    # plan as written raises where the SUM overflows, so it runs (#2006).
    # Doubles compared exactly, so that no other gate keeps it.
    u = ibis.table({"k": "int64", "v": "int64"}, name="u")
    sums = u.group_by("k").aggregate(total=u.v.sum())
    expr = T.left_join(sums, T.g == sums.k).select(T.id, T.g)
    report = sv.verify(expr, requires=KEY, ensures=[sv.equivalent(floats="exact")])
    assert "left_key_unused" in report._optimized_rules and report.rewrites.rules == ()
    assert any(i for i in report.assumed), report.assumed
    assert report._run_gate == "issues" and report._run_plan is None
    # An overflowing SUM stops the run, as the reference does.
    c = con()
    c.put("u", pa.table({"k": [1, 1], "v": [2**62, 2**62]}))
    with pytest.raises(PreconditionError, match="SUM of v fits 64 bits"):
        report.run(c, "polars")


def test_doubles_within_a_bound_keep_the_plan_as_written(rules):
    rules(DISTINCT)
    d = ibis.table({"id": "int64", "x": "float64"}, name="d")
    report = sv.verify(d.distinct(), requires={"d": [sv.unique("id")]})
    assert "distinct_key" in report._optimized_rules and report.rewrites.rules == ()
    assert report._run_gate == "near"


def test_a_stated_tolerance_keeps_the_plan_as_written(rules):
    # `sv.within` coarsens the doubles as `floats="plan"` does, and the verdict
    # rests on it in the same way (#2105).
    rules(DISTINCT)
    d = ibis.table({"id": "int64", "x": "float64"}, name="d")
    report = sv.verify(
        d.distinct(),
        requires={"d": [sv.unique("id")]},
        ensures=[sv.equivalent(floats=sv.within(abs=1e-6))],
    )
    assert "distinct_key" in report._optimized_rules and report.rewrites.rules == ()
    assert report._run_gate == "near"


def test_doubles_compared_exactly_take_the_rewrite(rules):
    rules(DISTINCT)
    d = ibis.table({"id": "int64", "x": "float64"}, name="d")
    report = sv.verify(
        d.distinct(), requires={"d": [sv.unique("id")]}, ensures=[sv.equivalent(floats="exact")]
    )
    assert report._run_gate is None


def test_a_function_the_plan_does_not_call_keeps_the_plan_as_written(rules):
    # GROUP BY through functional dependencies carries a dropped column by MIN,
    # which the plan as written does not call (ruling 129, question 4).
    rule = "GROUP BY columns that others determine"
    rules(rule)
    line = ibis.table({"k": "int64", "p": "int64"}, name="line")
    orders = ibis.table({"ok": "int64", "d": "int64"}, name="ord")
    expr = line.join(orders, line.k == orders.ok).group_by([line.k, orders.d]).agg(n=line.p.count())
    report = sv.verify(expr, requires={"ord": [sv.unique("ok")]})
    assert "group_by_determined" in report._optimized_rules and report.rewrites.rules == ()
    # The rewrite's MIN reads `list_null_order`, where every engine's table
    # leaves the reference, so the `near` gate, which comes first, keeps the
    # plan too (ruling 154).
    assert report._run_gate in ("near", "reads", "functions")


def test_a_writer_that_refuses_the_rewrite_runs_the_plan_as_written(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._run_plan is not None
    rewrite = json.dumps(report._run_plan)

    def writer(plan: str) -> str:
        if plan == rewrite:
            raise UnsupportedError("this engine's writer refuses the rewrite")
        return plan

    rechecked = []
    # Its table is DuckDB's: an engine the checker has no entry for runs the plan as
    # written (ruling 494 R3).
    plan = report._plan_to_run("translated", checked=True, engine="refusing", runs_on="duckdb")
    assert report._with_plan(plan, "refusing", writer, rechecked.append) != rewrite
    assert rechecked and rechecked[0] != rewrite
    assert report._run_gates == {"refusing": "writer"}
    # The gate is that engine's: the checker's stays, and another engine's run
    # takes the rewrite (ruling 150, C2).
    assert report._run_gate is None
    assert report._plan_to_run("translated", checked=True, engine="duckdb") == rewrite
    report.run(con(), "duckdb")
    assert "duckdb" not in report._run_gates


def test_each_engine_runs_the_rewrite_its_own_table_allows(rules):
    # The `near` gate asks the table of the engine the plan runs on (ruling 494 R3):
    # the checker answers per entry, and the run reads its own engine's answer.
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    rewrite = json.dumps(report._run_plan)
    assert report._run_engines == {"duckdb": True, "polars": True, "spark": True}
    report._run_engines = {"duckdb": True, "polars": False, "spark": True}
    assert report._plan_to_run("translated", checked=True, engine="duckdb") == rewrite
    assert report._plan_to_run("translated", checked=True, engine="polars") != rewrite
    assert report._run_gates == {"polars": "near"}


def test_an_engine_without_an_entry_runs_the_plan_as_written(rules):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    rewrite = json.dumps(report._run_plan)
    assert report._plan_to_run("translated", checked=True, engine="other") != rewrite
    assert report._run_gates == {"other": "near"}
    # A checker that gives no answer, as an older one does, leaves the run as before.
    report._run_engines = None
    assert report._plan_to_run("translated", checked=True, engine="other") == rewrite


def test_no_rewrite_no_engine_answer(rules):
    rules()
    report = sv.verify(T.distinct(), requires=KEY)
    assert report._run_plan is None and report._run_engines is None


@pytest.mark.parametrize("kind", ["translated", "transfer", "native", "unverified"])
def test_the_route_table_decides_which_plan_runs(rules, kind):
    rules(DISTINCT)
    report = sv.verify(T.distinct(), requires=KEY)
    rewrite = json.dumps(report._run_plan)
    taken = report._plan_to_run(kind, checked=True, engine=kind, runs_on="duckdb") == rewrite
    assert taken == routes.runs_rewrite(kind)
    assert report._run_gates.get(kind) == (None if taken else "route")
    # A native route runs the plan as written: "No, we want to reproduce the
    # user-written SQL closely" (maintainer, 2026-11-20, ruling 217 S5).
    assert routes.runs_rewrite(kind) == (kind in ("translated", "transfer"))


@needs_repo
def test_the_rule_ids_cover_the_checkers_rules():
    out = subprocess.run(
        [str(_checker_file()), "--rules"], capture_output=True, text=True, check=True
    ).stdout
    assert set(_REWRITE_RULES.values()) == {r["name"] for r in json.loads(out)}


@needs_repo
def test_the_doc_states_the_checkers_gate():
    out = subprocess.run(
        [str(_checker_file()), "--rules"], capture_output=True, text=True, check=True
    ).stdout
    table = {r["name"]: r["on"] for r in json.loads(out)}
    doc = (ROOT / "docs" / "optimizations.md").read_text()
    section = doc[doc.index("### When an engine runs a rewrite") :]
    rows = dict(
        (name, on == "on")
        for name, on in re.findall(r"^\| ([^|`]+?) \| (on|off) \|", section, re.M)
    )
    assert rows == table


@needs_repo
def test_the_gate_codes_are_the_checkers():
    """`RewriteGate` is the checker's `RunGate.name`, code for code (ruling 426 R2)."""
    from typing import get_args

    from sverify.report import RewriteGate

    lean = (ROOT / "SubstraitLean" / "RunPlan.lean").read_text()
    body = lean[lean.index("def RunGate.name") :]
    body = body[: body.index("\n\n")]
    assert set(get_args(RewriteGate)) == set(re.findall(r'=> "(\w+)"', body))


def test_the_run_reasons_are_those_a_run_writes():
    """`RewriteRunReason` is every reason `run` and `to_sql` write into
    `Rewrites.runs` (ruling 426 R2)."""
    import inspect
    from typing import get_args

    from sverify import report as report_module
    from sverify.report import RewriteRunReason

    written = set(re.findall(r'_run_gates\[\w+\] = "(\w+)"', inspect.getsource(report_module)))
    assert set(get_args(RewriteRunReason)) == written


def test_run_takes_the_rewrite_by_default_and_to_sql_does_not():
    """A rewrite is taken by default exactly where its preconditions are checked
    on the data: `run` checks them, `to_sql` checks nothing (ruling 426, item 2)."""
    import inspect

    assert inspect.signature(sv.Report.run).parameters["optimize"].default is True
    assert inspect.signature(sv.Report.to_sql).parameters["optimize"].default is False
    report = sv.verify(T.distinct(), requires=KEY)
    c = con()
    report.run(c, "duckdb")
    assert report.rewrites.runs == {}
    report.to_sql("duckdb")
    assert report.rewrites.runs == {"to_sql": "unchecked"}


def test_the_rewrites_round_trip_through_the_json():
    """The report's JSON writes `rewrites` as `Report.rewrites` gives it: the
    rules by id, the gate and each run's reason (format 6, ruling 426)."""
    report = sv.verify(T.distinct(), requires=KEY)
    report.run(con(), "duckdb", optimize=False)
    doc = json.loads(report.to_json())
    assert "run_gate" not in doc
    assert doc["rewrites"] == {
        "rules": ["distinct_key"],
        "gate": None,
        "runs": {"duckdb": "optimize"},
    }
    assert sv.Report.from_json(doc).rewrites == report.rewrites


def test_a_transform_proves_again_under_other_rules(rules):
    """#4646: turning the rewrite rules on gives the transform the rewrite a
    fresh `verify` gives, not the plan as written: each call asks the checker
    with the rules of now (ruling 482, F2)."""

    @sv.transform(requires=KEY)
    def distinct(t):
        return t.distinct()

    seen = []
    rules()
    distinct(T)
    seen.append(distinct.report)
    rules(DISTINCT)
    distinct(T)
    seen.append(distinct.report)
    assert [r is not None and r._run_plan is not None for r in seen] == [False, True]


#: Two projections of `NULL, NULL` whose types differ: a grouping set's, or a query's
#: own, and the padding of a `FULL JOIN`.
CLASHES = {
    "rollup": "(SELECT b, a FROM u GROUP BY ROLLUP (b, a))",
    "cube": "(SELECT a FROM u GROUP BY CUBE (b, a))",
    "grouping sets": "(SELECT b, a FROM u GROUP BY GROUPING SETS ((b, a), ()))",
    "union": "(SELECT b, a FROM u UNION ALL SELECT CAST(NULL AS VARCHAR), CAST(NULL AS BIGINT))",
}


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("other", CLASHES)
def test_a_full_joins_padding_has_its_own_types(engine, other):
    """It took the other projection's, so on DuckDB `p` came back as text and the
    largest of 9 and 10 was '9', proved (#5398)."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    rows = pa.table({"a": [9, 10], "b": ["x", "y"], "c": [7, 20]})
    c = sv.connect()
    c.put("t", rows)
    c.put("u", rows)
    columns = {"a": "int64", "b": "string", "c": "int64"}
    left = "(SELECT a AS p, c AS q FROM t) x"
    for joined in (f"{left} FULL JOIN {CLASHES[other]} y", f"{CLASHES[other]} y FULL JOIN {left}"):
        source = f"{joined} ON x.p = y.a"
        tables = {"t": columns, "u": columns}
        top = sv.verify(f"SELECT max(x.p) AS m, max(y.a) AS n FROM {source}", tables=tables)
        assert top.verdict is sv.Verdict.PROVED
        assert top.run(c, engine).to_pylist() == [{"m": 10, "n": 10}]
        plain = sv.verify(f"SELECT x.p, x.q, y.a FROM {source}", tables=tables)
        assert plain.run(c, engine).schema.types == [pa.int64()] * 3


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("groups", ["ROLLUP (s, z, u.id)", "GROUPING SETS ((s, z, u.id), ())"])
def test_a_filter_on_a_full_join_below_grouping_sets_compares_numbers(engine, groups):
    """It compared 9 and 10 as text and kept the other row, proved, though the result's
    types were right (#5398)."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    t = pa.table({"id": [1, 2], "a": [9, 10], "b": [10, 9]})
    u = pa.table({"id": [1, 2], "s": ["x", "y"], "z": ["p", "q"]})
    c = sv.connect()
    c.put("t", t)
    c.put("u", u)
    joined = "(SELECT a, b, id AS i FROM t) k FULL JOIN u ON k.i = u.id"
    query = f"SELECT s, z, u.id FROM {joined} WHERE a < b GROUP BY {groups}"
    report = sv.verify(query, tables={"t": t.schema, "u": u.schema})
    assert report.verdict is sv.Verdict.PROVED
    rows = {tuple(row.values()) for row in report.run(c, engine).to_pylist()}
    assert ("x", "p", 1) in rows and not any("y" in row for row in rows)


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_a_filter_on_a_full_join_below_a_rollup_runs(engine):
    """Only one side was text, so the run stopped (#5398)."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    c = sv.connect()
    c.put("t", pa.table({"a": [9, 10]}))
    c.put("u", pa.table({"a": [9, 8], "s": ["x", "y"]}))
    joined = "(SELECT a AS k FROM t) r FULL JOIN u ON u.a = r.k"
    query = f"SELECT u.s AS o FROM {joined} WHERE k > 0 GROUP BY ROLLUP (u.s)"
    tables = {"t": {"a": "int64"}, "u": {"a": "int64", "s": "string"}}
    report = sv.verify(query, tables=tables)
    assert report.verdict is sv.Verdict.PROVED
    out = report.run(c, engine).to_pylist()
    assert sorted(str(row["o"]) for row in out) == ["None", "None", "x"]


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_a_full_join_with_a_query_of_only_nulls_keeps_its_types(engine):
    """No grouping set is needed for the clash of #5398."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    c = sv.connect()
    c.put("t", pa.table({"a": [9, 10]}))
    c.put("u", pa.table({"a": [1]}))
    source = "(SELECT a FROM t) x FULL JOIN (SELECT CAST(NULL AS VARCHAR) AS d FROM u) y ON FALSE"
    tables = {"t": {"a": "int64"}, "u": {"a": "int64"}}
    report = sv.verify(f"SELECT max(x.a) AS m FROM {source}", tables=tables)
    assert report.verdict is sv.Verdict.PROVED
    out = report.run(c, engine)
    assert out.to_pylist() == [{"m": 10}] and out.schema.types == [pa.int64()]


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("rows", [2, 0])
def test_columns_of_only_nulls_have_their_declared_types(engine, rows):
    """Typed NULLs beside each other lose their types in the plan (#5403): DuckDB gives no
    type back, and Polars an integer's."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    c = sv.connect()
    c.put("t", pa.table({"a": pa.array(range(rows), pa.int64())}))
    types = {
        "n": "BIGINT",
        "s": "VARCHAR",
        "d": "DATE",
        "m": "DECIMAL(10, 2)",
        "x": "DOUBLE",
    }
    nulls = [f"(SELECT CAST(NULL AS {ty}) AS {name} FROM t) q{name}" for name, ty in types.items()]
    report = sv.verify(f"SELECT * FROM {', '.join(nulls)}", tables={"t": {"a": "int64"}})
    out = report.run(c, engine)
    assert out.num_rows == rows ** len(types)
    assert out.schema.field("s").type in (pa.string(), pa.large_string())
    declared = {name: ty.to_pyarrow() for name, ty in report.output.items()}
    assert {**declared, "s": out.schema.field("s").type} == {f.name: f.type for f in out.schema}
