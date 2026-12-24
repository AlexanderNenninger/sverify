"""The replay of Spark's golden files through the Spark SQL lift (#2615 S1,
`sverify_dev.spark_replay`): its setup reader, its reading of golden rows and
its comparison, on texts of its own; and the ledgers it writes."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import ibis
import pytest
import sqlglot as sg

from _repo import needs_repo
from sverify_dev import spark_replay as sr

pytestmark = pytest.mark.backend("spark")


def _session(*statements: str) -> sr.Session:
    session = sr.Session()
    for s in statements:
        assert sr.setup(session, sg.parse_one(s, read="spark"), s) is not None
    return session


def test_a_values_view_takes_sparks_literal_types() -> None:
    s = _session(
        "CREATE TEMPORARY VIEW testData AS SELECT * FROM VALUES (1, 'a'), (2147483648, NULL) "
        "AS testData(a, b)"
    )
    t = s.tables["testData"]
    assert t is not None
    assert dict(t.schema.items()) == {"a": ibis.dtype("int64"), "b": ibis.dtype("string")}
    assert t.rows == [(1, "a"), (2147483648, None)]


def test_a_table_takes_rows_that_fit_its_columns() -> None:
    s = _session("CREATE TABLE t (k INT, v STRING)", "INSERT INTO t VALUES (1, 'x'), (2, NULL)")
    t = s.tables["t"]
    assert t is not None and t.rows == [(1, "x"), (2, None)]
    s = _session("CREATE TABLE t (k INT)", "INSERT INTO t VALUES ('x')")
    assert s.tables["t"] is None  # a string for an INT: not read (H2)


def test_a_view_spark_coerces_is_not_read() -> None:
    s = _session("CREATE TEMPORARY VIEW v AS VALUES (1), ('a') AS v(x)")
    assert s.tables["v"] is None


def test_golden_cells_parse_by_type_and_a_string_null_is_ambiguous() -> None:
    types = [ibis.dtype(t) for t in ("int64", "string", "boolean", "decimal(4, 2)")]
    assert sr.cells("1\tNULL\ttrue\t1.50", types) == [
        {1},
        {None, "NULL"},
        {True},
        {Decimal("1.50")},
    ]
    assert sr.cells("NULL\tx\tfalse\tNULL", types) == [{None}, {"x"}, {False}, {None}]
    assert sr.cells("1\tx", types) is None  # another width (G1)
    assert sr.cells("one\tx\ttrue\t1", types) is None


def test_golden_doubles_parse_as_java_prints_them_and_match_to_six_decimals() -> None:
    """#3258: a double cell is Java's text; the model's doubles, printed to six
    decimals, match it closely, with NaN, the infinities and a zero's sign exact."""
    types = [ibis.dtype("float64")] * 5
    cand = sr.cells("1.0\t1.0E20\t-0.0\tNaN\t-Infinity", types)
    assert cand is not None
    assert sr.compare([(1.0, 1e20, -0.0, float("nan"), float("-inf"))], [cand])
    assert not sr.compare([(1.0, 1e20, 0.0, float("nan"), float("-inf"))], [cand])
    third, one = sr.cells("0.3333333333333333", types[:1]), sr.cells("1.0", types[:1])
    assert third is not None and one is not None
    assert sr.compare([(0.333333,)], [third])
    assert not sr.compare([(0.3334,)], [third])
    assert not sr.compare([(1,)], [one])  # an integer is no double
    assert sr.cells("1", types[:1]) is None
    assert sr.cells("inf", types[:1]) is None


def test_rows_compare_as_bags_unless_sorted() -> None:
    golden = [[{1}], [{2}]]
    assert sr.compare([(2,), (1,)], golden)
    assert not sr.compare([(2,), (1,)], golden, keys=[0])
    assert not sr.compare([(1,)], golden)
    assert not sr.compare([(True,), (2,)], [[{1}], [{2}]])  # True is no 1


def test_rows_tied_on_the_sort_keys_come_in_any_order() -> None:
    golden = [[{1}, {"b"}], [{1}, {"a"}], [{2}, {"c"}]]
    assert sr.compare([(1, "a"), (1, "b"), (2, "c")], golden, keys=[0])
    assert not sr.compare([(1, "a"), (1, "b"), (2, "c")], golden, keys=[0, 1])
    assert not sr.compare([(2, "c"), (1, "a"), (1, "b")], golden, keys=[0])


def test_a_sort_key_outside_the_output_is_not_read() -> None:
    def keys(q: str) -> list[int] | None:
        return sr._sort_columns(sg.parse_one(q, read="spark").args["order"], ["a", "b"])

    assert keys("SELECT a, b FROM t ORDER BY b, 1") == [1, 0]
    assert keys("SELECT b FROM t ORDER BY c") is None  # its ties are not in the rows
    assert keys("SELECT a, b FROM t ORDER BY 0") is None
    assert keys("SELECT a, b FROM t ORDER BY a + 1") is None


def test_a_views_column_list_names_its_columns() -> None:
    session = _session(
        "CREATE TEMPORARY VIEW v(a, b) AS VALUES (1, 2), (3, 4)",
        "CREATE TEMPORARY VIEW w(x) AS SELECT b FROM v",
        "CREATE TEMPORARY VIEW short(x) AS SELECT a, b FROM v",
    )
    v, w = session.tables["v"], session.tables["w"]
    assert v is not None and v.schema.names == ("a", "b") and v.rows == [(1, 2), (3, 4)]
    assert w is not None and w.schema.names == ("x",) and w.rows == [(2,), (4,)]
    assert session.tables["short"] is None  # Spark rejects it


def test_a_view_is_unknown_once_a_table_it_reads_changes() -> None:
    s = _session(
        "CREATE TABLE t (k INT)",
        "CREATE VIEW v AS SELECT k FROM t",
        "CREATE TABLE u AS SELECT k FROM t",
    )
    assert s.tables["v"] is not None and s.tables["u"] is not None
    sr.setup(s, sg.parse_one("INSERT INTO t VALUES (1)", read="spark"), "")
    assert s.tables["v"] is None  # Spark reads the view at the query: a row
    assert s.tables["u"] is not None and s.tables["u"].rows == []  # a copy: none


def test_statements_the_reader_cannot_follow_leave_every_table_unknown() -> None:
    for stmt in (
        "USE db1",
        "EXECUTE IMMEDIATE 'INSERT INTO t VALUES (1)'",
        "ALTER TABLE t ADD COLUMN c INT",
    ):
        s = _session("CREATE TABLE t (k INT)")
        sr.setup(s, sg.parse_one(stmt, read="spark"), stmt)
        assert s.tables["t"] is None, stmt
    s = _session(
        "CREATE TABLE t (k INT)", "DESCRIBE t", "SHOW TABLES", "SET spark.sql.ansi.enabled=true"
    )
    assert s.tables["t"] is not None


def test_collated_and_qualified_tables_are_not_read() -> None:
    s = _session("CREATE TABLE t (s STRING COLLATE UTF8_LCASE, n INT NOT NULL)")
    assert s.tables["t"] is None
    assert _session("CREATE TABLE t (n INT NOT NULL)").tables["t"] is not None
    assert _session("CREATE TABLE db1.t (n INT)").tables["t"] is None
    with pytest.raises(sr.Skip):
        q = "SELECT n FROM db1.t"
        sr._lift(_session("CREATE TABLE t (n INT)"), q, sg.parse_one(q, read="spark"))


@needs_repo
def test_no_disagreement_is_stored_without_its_issue() -> None:
    """A disagreement is a lift or model finding: fixed before its ledger is
    stored, or recorded with the issue that tracks it."""
    for area, led in sr.stored_ledgers().items():
        for r in led["results"]:
            assert r["cls"] != "disagree" or r.get("issue"), f"{area}:{r['line']}"


def test_a_refusal_waits_on_its_issue_its_upstream_bug_or_a_design() -> None:
    assert sr.waits_on("X is not read in Spark SQL yet", 866) == {"issue": 866}
    assert sr.waits_on("a unary + is not read in Spark SQL: SQLGlot drops it (SG-12)") == {
        "upstream": "SG-12"
    }
    assert "design" in sr.waits_on("abs of a string is not supported; write this step in Ibis")
    # The issue is the refusal's field: a message that names one is not read for it (#3410).
    assert sr.waits_on("WITH RECURSIVE is not supported yet (#320)") == {}
    assert sr.waits_on("something new") == {}


def test_a_refusal_with_a_hint_keeps_its_issue() -> None:
    """#3405: a refusal with a hint has no "tracked in #N" in its message; its
    issue is the field the ledger reads."""
    from sverify.plan_json import SqlUnsupported

    q = "SELECT LOG(2, n) FROM t"
    with pytest.raises(SqlUnsupported) as e:
        sr._lift(_session("CREATE TABLE t (n INT)"), q, sg.parse_one(q, read="spark"))
    assert "tracked in" not in str(e.value) and e.value.issue == 3499
    assert sr.waits_on(str(e.value), e.value.issue) == {"issue": 3499}


@needs_repo
def test_every_refusal_waits_on_something() -> None:
    """#867: a refusal is filed per construct, by the issue or upstream bug its
    message names, or a design reason (`DESIGNS`). A refusal with none is a
    message to give its issue, or a design to record."""
    for area, led in sr.stored_ledgers().items():
        for r in led["results"]:
            if r["cls"] == "refused":
                assert {"issue", "upstream", "design"} & r.keys(), f"{area}:{r['line']}"


@needs_repo
def test_the_ledgers_count_their_results() -> None:
    for led in sr.stored_ledgers().values():
        assert led["license"] == "Apache-2.0" and led["spark"] == "v4.3.0"
        counts = dict.fromkeys(sr.OUTCOMES, 0)
        for r in led["results"]:
            counts[r["cls"]] += 1
            assert "sql" not in r  # query hashes only
        assert led["summary"] == counts


def test_a_view_sqlglot_cannot_print_is_not_read() -> None:
    """SQLGlot prints `parse_json(s)` as `s` in Spark's SQL: the view is not
    read from that text (variant-field-extractions.sql.out L266)."""
    s = _session("CREATE TEMP VIEW v AS SELECT parse_json('{}') AS j")
    assert s.tables["v"] is None
    assert _session("CREATE TEMP VIEW v AS SELECT 1 AS j").tables["v"] is not None


def test_inserts_the_reader_cannot_follow_leave_the_table_unknown() -> None:
    for stmt in ("INSERT INTO t (v, k) VALUES ('x', 1)", "INSERT OVERWRITE t VALUES (1, 'x')"):
        s = _session("CREATE TABLE t (k INT, v STRING)")
        sr.setup(s, sg.parse_one(stmt, read="spark"), stmt)
        assert s.tables["t"] is None, stmt


def test_create_if_not_exists_keeps_the_table() -> None:
    s = _session("CREATE TABLE t (k INT)", "INSERT INTO t VALUES (1)")
    sr.setup(s, sg.parse_one("CREATE TABLE IF NOT EXISTS t (k STRING)", read="spark"), "")
    t = s.tables["t"]
    assert t is not None and t.rows == [(1,)] and t.schema["k"].is_int32()


def test_golden_schemas_parse_and_compare_by_type() -> None:
    i32, i64 = ibis.dtype("int32"), ibis.dtype("int64")
    assert sr.schema_types("struct<k:int,count(1):bigint>") == [i32, i64]
    assert sr.schema_types("struct<(a, b):decimal(10,2)>") == [ibis.dtype("decimal(10, 2)")]
    assert sr.schema_types("struct<a:array<int>>") is None  # not read (G1)
    assert sr.schema_types("struct<s:string collate UTF8_LCASE>") is None
    assert sr.same_types([i32.copy(nullable=False)], [i32])
    assert not sr.same_types([i32], [i64])  # INT for BIGINT: a disagreement


def test_a_raise_agrees_only_with_its_error_classs_issue_kinds() -> None:
    assert sr._issue("Substrait.Issue.wraps") in sr.RAISES["ARITHMETIC_OVERFLOW"][1]
    assert sr._issue("Substrait.Issue.divByZero") not in sr.RAISES["ARITHMETIC_OVERFLOW"][1]
    assert sr._issue("Substrait.Issue.divByZero") in sr.RAISES["DIVIDE_BY_ZERO"][1]
    # #4667: the run-time errors of cast.sql and decimalArithmeticOperations.sql.
    assert sr._issue("Substrait.Issue.badCast") in sr.RAISES["CAST_OVERFLOW"][1]
    out_of_range = sr.RAISES["NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION"][1]
    assert sr._issue("Substrait.Issue.overflow") in out_of_range
    assert sr._issue("Substrait.Issue.divByZero") in sr.RAISES["REMAINDER_BY_ZERO"][1]


@needs_repo
def test_every_raise_names_a_fact_that_exists() -> None:
    from sverify_dev.facts import facts_dir

    for error, (fact, _) in sr.RAISES.items():
        assert (facts_dir("spark") / f"{fact}.json").is_file(), error


def test_the_engine_side_compares_the_engines_rows_with_the_golden_ones() -> None:
    from sverify.engines import UnsupportedError

    golden = [[{1}], [{2}]]

    def refuse(plan: object, tables: object) -> list[tuple]:
        raise UnsupportedError("no Spark SQL for this")

    def fail(plan: object, tables: object) -> list[tuple]:
        raise RuntimeError("boom")

    assert sr.engine_side(lambda p, t: [(2,), (1,)], {}, {}, golden, None) == "agree"
    assert sr.engine_side(lambda p, t: [(1,), (2,)], {}, {}, golden, [0]) == "agree"
    assert sr.engine_side(lambda p, t: [(2,), (1,)], {}, {}, golden, [0]).startswith("disagree")
    assert sr.engine_side(refuse, {}, {}, golden, None) == "refused: no Spark SQL for this"
    assert sr.engine_side(fail, {}, {}, golden, None) == "raises: RuntimeError"

    def oom(plan: object, tables: object) -> list[tuple]:
        raise RuntimeError("calling o46.sql.\n: java.lang.OutOfMemoryError: Java heap space")

    assert sr.engine_side(oom, {}, {}, golden, None) == (
        "raises: RuntimeError: java.lang.OutOfMemoryError"
    )


def test_the_engine_gate_fails_on_a_lost_agreement_or_a_new_disagreement() -> None:
    rel = "results/a.sql.out"
    was = {rel: {"1": "agree", "2": "refused: x", "3": "disagree: 1 rows, golden 2"}}
    assert sr.engine_changes({rel: {"1": "agree", "2": "refused: y"}}, was) == []
    assert sr.engine_changes({rel: {"1": "agree", "3": "disagree: 1 rows, golden 2"}}, was) == []
    assert sr.engine_changes({rel: {"3": "disagree: 1 rows, golden 2"}}, was) == [
        "a:1: engine agree -> gone"
    ]
    assert sr.engine_changes({rel: {}}, {rel: {"2": "refused: x"}}) == []
    assert sr.engine_changes({rel: {"1": "refused: x"}}, was) == ["a:1: engine agree -> refused: x"]
    assert sr.engine_changes({rel: {"1": "agree", "4": "disagree: 0 rows, golden 1"}}, was) == [
        "a:4: engine None -> disagree: 0 rows, golden 1"
    ]
    assert sr.engine_changes({rel: {"1": "agree", "5": "raises: E"}}, was) == [
        "a:5: engine None -> raises: E"
    ]
    assert sr.engine_changes({rel: {"1": "agree", "6": "refused: z"}}, was) == []


def test_a_stored_engine_outcome_keeps_its_issue() -> None:
    rel = "results/a.sql.out"
    was = {rel: {"1": "raises: E (#3298)"}}
    assert sr.engine_changes({rel: {"1": "raises: E"}}, was) == []
    assert sr.engine_changes({rel: {"1": "agree"}}, was) == []  # the fix landed


@needs_repo
def test_every_engine_raise_or_disagreement_names_its_issue() -> None:
    """As a model-side disagreement, an engine-side one is fixed before
    engine.json is stored, or recorded with the issue that tracks it."""
    for rel, lines in json.loads(sr.ENGINE.read_text()).items():
        for line, v in lines.items():
            if not v.startswith(("agree", "refused")):
                assert sr._TRACKED.search(v), f"{rel}:{line}: {v}"


def test_sverify_sql_keeps_a_refusals_issue() -> None:
    """`sverify.sql` re-raises the lift's refusal with its issue, which the
    CLI's JSON error carries (#3410)."""
    import sverify as sv

    t = ibis.table({"amount": "string"}, name="t")
    with pytest.raises(sv.errors.UnsupportedError) as e:
        sv.sql("SELECT CAST('amount' AS BIGINT) AS n FROM t", dialect="spark", tables={"t": t})
    assert e.value.issue == 3499


def test_a_checker_refusal_is_a_refusal_with_its_message() -> None:
    """Ruling 481 K2: the checker's exit 1 with an `error:` line is a refusal,
    waiting on the coverage issues as DuckDB's replay files it; any other
    failure of the checker is not."""
    import subprocess

    refused = subprocess.CalledProcessError(1, "substrait-check", "", "error: RANGE offset type\n")
    message = sr._checker_refusal(refused)
    assert message is not None and "RANGE offset type" in message
    assert "design" in sr.waits_on(message)
    crashed = subprocess.CalledProcessError(2, "substrait-check", "", "error: out of memory\n")
    assert sr._checker_refusal(crashed) is None
    assert sr._checker_refusal(subprocess.CalledProcessError(1, "x", "", "panic\n")) is None
    assert sr._checker_refusal(ValueError("x")) is None


@pytest.mark.parametrize(
    ("query", "ks", "ties"),
    [
        # `lag` reads the order of tied rows; with keys that tie, the golden
        # row order is one of several (ruling 481 C1).
        ("SELECT k, lag(v) OVER (ORDER BY k) AS r FROM t", [1, 1, 2], True),
        ("SELECT k, lag(v) OVER (ORDER BY k) AS r FROM t", [1, 2, 3], False),
        # `cume_dist` is the same on tied rows.
        ("SELECT k, cume_dist() OVER (ORDER BY k) AS r FROM t", [1, 1, 2], False),
        ("SELECT k, count(*) OVER () AS n FROM t", [1, 1, 2], False),
        # No window: the writer's reader is not asked, so a plan it refuses passes.
        ("SELECT a.k FROM t AS a JOIN t AS b ON a.k <=> b.k", [1, 1, 2], False),
        # The lift's own window, numbering duplicates, gives one bag.
        ("SELECT k FROM t EXCEPT ALL SELECT k FROM t WHERE v = 0", [1, 1, 2], False),
    ],
)
def test_a_window_on_tied_rows_is_skipped_for_ties(query: str, ks: list[int], ties: bool) -> None:
    from sverify_spark.sql import lift_spark

    lifted = lift_spark(query, {"t": ibis.schema({"k": "int64", "v": "int64"})})
    rows = [(k, i) for i, k in enumerate(ks)]
    stmt = sg.parse_one(query, read="spark")
    assert sr._window_ties(stmt, lifted.plan, {"t": rows}) is ties


def test_a_setting_off_what_the_profile_or_the_lift_assumes_skips_the_queries() -> None:
    """A golden file's `SET` puts the queries after it under its value
    (group-by-alias.sql's `groupByAliases=false`, #4667)."""
    assert sr._off_settings({"spark.sql.groupByAliases": "false"}) == (
        "spark.sql.groupByAliases=false"
    )
    assert sr._off_settings({"spark.sql.ansi.enabled": "false"}) == "spark.sql.ansi.enabled=false"
    on = {"spark.sql.ansi.enabled": "true", "spark.sql.groupByAliases": "true"}
    assert sr._off_settings(on) is None
    assert sr._off_settings({"spark.sql.crossJoin.enabled": "false"}) is None
    assert sr._set_statement("set spark.sql.groupByAliases=false") == (
        "spark.sql.groupByAliases",
        "false",
    )
    assert sr._set_statement("SET spark.sql.ansi.enabled = true;") == (
        "spark.sql.ansi.enabled",
        "true",
    )
    assert sr._set_statement("SELECT 1") is None


def test_a_query_spark_rejects_before_it_runs_disagrees_where_the_lift_reads_it(
    tmp_path: Path,
) -> None:
    """#4667: Spark's analysis or parse error, beside a query the lift reads,
    is a disagreement, since no data makes the two agree; an error at run time
    that `RAISES` doesn't name is skipped (G4)."""

    def golden(error: str) -> str:
        cls, java = error.split(" ")
        body = f'{{\n  "errorClass" : "{cls}",\n  "sqlState" : "42803"\n}}'
        head = "-- !query\nSELECT 1 AS a\n-- !query schema\nstruct<>\n-- !query output\n"
        return f"{head}{java}\n{body}\n"

    rel = "results/a.sql.out"
    (tmp_path / "results").mkdir()
    cases = {
        "MISSING_AGGREGATION org.apache.spark.sql.catalyst.ExtendedAnalysisException": "disagree",
        "PARSE_SYNTAX_ERROR org.apache.spark.sql.catalyst.parser.ParseException": "disagree",
        "INVALID_INDEX org.apache.spark.SparkArrayIndexOutOfBoundsException": "skipped",
    }
    for error, cls in cases.items():
        (tmp_path / rel).write_text(golden(error))
        [row] = sr.replay_file(tmp_path, rel)
        assert row["cls"] == cls, row
