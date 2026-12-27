"""Arithmetic widened by a cast to BIGINT runs at 64 bits wherever it stands (#5543).

The model's integers have no width, so the checker's written plan must say that
`CAST(a AS BIGINT) + CAST(b AS BIGINT)` is wide: written as `a + b`, an engine's plan read
it back at the columns' width, and checked the proved query against 32 bits."""

import json
import re
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._plan_read import function_names, objects
from sverify.engine import run_plan, written_plan
from sverify.engines import run, run_sharded
from sverify.errors import PreconditionError
from sverify.incremental import BEFORE_NARROW, MEANING_CHANGES, plan_digest, unseen_changes

T = pa.table(
    {
        "g": pa.array([1, 1, 2], pa.int64()),
        "a": pa.array([2_000_000_000, -(2**31), 7], pa.int32()),
        "b": pa.array([2_000_000_000, -1, 3], pa.int32()),
        "s": pa.array([32_000, -(2**15), 7], pa.int16()),
        "i": pa.array([120, -128, 7], pa.int8()),
    }
)

WIDE = "a::BIGINT + b::BIGINT"
QUERIES = {
    "max": f"SELECT max({WIDE}) AS q FROM t",
    "min": f"SELECT min({WIDE}) AS q FROM t",
    "sum": f"SELECT sum({WIDE}) AS q FROM t",
    "avg": f"SELECT avg({WIDE}) AS q FROM t",
    "one-cast": "SELECT max(a::BIGINT + b) AS q FROM t",
    "product": "SELECT max(a::BIGINT * b::BIGINT) AS q FROM t",
    "count-distinct": f"SELECT count(DISTINCT {WIDE}) AS q FROM t",
    "distinct": f"SELECT DISTINCT {WIDE} AS q FROM t",
    "quotient": "SELECT max(a::BIGINT // b) AS q FROM t",
    "quotient-both-casts": "SELECT max(a::BIGINT // b::BIGINT) AS q FROM t",
    "quotient-of-least": "SELECT max(least(a, b)::BIGINT // b) AS q FROM t",
    "quotient-of-a-quotient": "SELECT min((a::BIGINT // b) // b) AS q FROM t",
    "quotient-group-key": "SELECT a::BIGINT // b AS q, count(*) AS n FROM t GROUP BY 1",
    "quotient-window": "SELECT a, max(a::BIGINT // b) OVER (PARTITION BY g) AS q FROM t",
    "quotient-filter": "SELECT DISTINCT g FROM t WHERE a::BIGINT // b > 2147483647",
    "having": f"SELECT g FROM t GROUP BY g HAVING max({WIDE}) > 3000000000",
    "subquery": f"SELECT a FROM t WHERE a < (SELECT max({WIDE}) FROM t)",
    # The sum stands apart from the aggregate or window function that has the plan read again.
    "beside-a-window": (
        "SELECT a::BIGINT * b::BIGINT AS q, lead(s::BIGINT) OVER (ORDER BY a) AS l FROM t"
    ),
    "beside-a-window-over-a-join": (
        "SELECT t.a::BIGINT + t.b::BIGINT AS q, lead(t.a) OVER (ORDER BY t.a) AS l"
        " FROM t JOIN (SELECT DISTINCT g FROM t) u ON t.g = u.g"
    ),
    "qualify": (
        f"SELECT {WIDE} AS q FROM t QUALIFY row_number() OVER (PARTITION BY g ORDER BY a) = 1"
    ),
    "scalar-subquery": f"SELECT {WIDE} AS q, (SELECT max(g) FROM t) AS m FROM t",
    "not-in": f"SELECT {WIDE} AS q FROM t WHERE g NOT IN (SELECT g FROM t WHERE g > 1)",
    "union": f"SELECT {WIDE} AS q FROM t UNION SELECT g AS q FROM t",
    "intersect": f"SELECT {WIDE} AS q FROM t INTERSECT SELECT {WIDE} AS q FROM t",
    "except": f"SELECT {WIDE} AS q FROM t EXCEPT SELECT g AS q FROM t",
    "cast-back": "SELECT max((s::BIGINT + s::BIGINT)::INTEGER) AS q FROM t",
    "cast-back-negated": "SELECT min((-(s::BIGINT) - s::BIGINT)::INTEGER) AS q FROM t",
    "cast-back-product": "SELECT max((i::BIGINT * i::BIGINT)::SMALLINT) AS q FROM t",
    "difference": "SELECT min(a::BIGINT - s::BIGINT) AS q FROM t",
    "negated": "SELECT max(-(a::BIGINT)) AS q FROM t",
    "smallint": "SELECT max(s::BIGINT + s::BIGINT) AS q FROM t",
    "smallint-product": "SELECT max(s::BIGINT * s::BIGINT) AS q FROM t",
    "tinyint": "SELECT max(i::BIGINT + i::BIGINT) AS q FROM t",
    "smallint-as-integer": "SELECT max(s::INTEGER + s::INTEGER) AS q FROM t",
    "group-key": f"SELECT {WIDE} AS q, count(*) AS n FROM t GROUP BY 1",
    "case": f"SELECT max(CASE WHEN g = 1 THEN {WIDE} ELSE 0 END) AS q FROM t",
    "coalesce": f"SELECT max(coalesce({WIDE}, 0)) AS q FROM t",
    "filter": f"SELECT max(a) FILTER (WHERE {WIDE} > 5) AS q FROM t",
    "window-max": f"SELECT a, max({WIDE}) OVER (PARTITION BY g) AS q FROM t",
    "window": f"SELECT a, sum({WIDE}) OVER (PARTITION BY g) AS q FROM t",
    "cte": f"WITH c AS (SELECT {WIDE} AS x FROM t) SELECT max(x) AS q FROM c",
    "over-a-cte": f"WITH c AS (SELECT {WIDE} AS x, a FROM t) SELECT max(x + a) AS q FROM c",
    "over-a-max": "WITH c AS (SELECT max(a::BIGINT) AS x, max(b) AS y FROM t)"
    " SELECT x + y AS q FROM c",
}


def rows(result):
    return sorted(tuple(r.values()) for r in result.to_pylist())


def _proved(query: str) -> sv.Report:
    """The report of one of `QUERIES`, whose quotients all divide by `b`."""
    requires = {"t": [ibis._.b != 0]} if "//" in query else None
    return sv.verify(query, tables={"t": T.schema}, requires=requires)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("name", QUERIES)
def test_widened_arithmetic_is_not_checked_narrow(name, engine):
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip(engine)
    con = sv.connect(engine)
    con.put("t", T)
    raw = duckdb.connect()
    raw.register("t", T)
    query = QUERIES[name]
    report = _proved(query)
    assert report.verdict in ("proved", "proved_with_checks"), report
    assert rows(report.run(con, engine)) == rows(raw.sql(query).to_arrow_table())


def outcome(query, table, engine):
    """The rows the engine's plan of `query` gives over `table`, or `"stops"`. The plan runs by
    itself: a report's run would stop at an inferred precondition before the engine's check."""
    con = sv.connect(engine)
    con.put("t", table)
    plan = sv.verify(query, tables={"t": T.schema}).internal_plan
    assert plan is not None
    try:
        return rows(run_plan(con, written_plan(plan), engine))
    except Exception as error:
        if not re.search("out of range|conversion|overflow", str(error), re.I):
            raise
        return "stops"


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(
    ("expression", "fits"),
    [
        ("a::BIGINT + b::BIGINT", True),  # no cast around it
        ("-(s::BIGINT)", True),
        ("a + b", False),  # the column's own check
        ("-s", False),
        ("(s::BIGINT + s::BIGINT)::INTEGER", True),  # cast to more than the columns' width
        ("(a::BIGINT + b::BIGINT)::INTEGER", False),  # cast to their width
        ("(s + s)::INTEGER", False),  # the column's own check, under a wider cast
        ("(s + s)::BIGINT + a", False),
        ("a::BIGINT // b", True),
        ("a // b", False),
        ("(a::BIGINT // b)::INTEGER", False),
    ],
)
def test_both_readers_of_the_written_form_agree(expression, fits, engine):
    """An engine's writer reads a plain select's plan itself, and the checker reads the one
    of an aggregate first: the same arithmetic has one meaning in both."""
    pytest.importorskip(engine)
    for table in (T, T.slice(2)):  # the last row fits everywhere
        plain = outcome(f"SELECT {expression} AS q FROM t", table, engine)
        assert (plain != "stops") == (fits or len(table) == 1)
        for measure, pick in (("min", 0), ("max", -1)):
            want = plain if plain == "stops" else [plain[pick]]
            assert outcome(f"SELECT {measure}({expression}) AS q FROM t", table, engine) == want


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("mutate", [False, True], ids=["inline", "mutate"])
def test_ibis_aggregates_a_widened_sum(mutate, engine):
    pytest.importorskip(engine)
    con = sv.connect(engine)
    con.put("t", T)
    t = ibis.table(T.schema, name="t")
    x = t.a.cast("int64") + t.b.cast("int64")
    m = t.mutate(x=x)
    report = sv.verify(m.aggregate(q=m.x.max()) if mutate else t.aggregate(q=x.max()))
    assert report.verdict == "proved", report
    assert rows(report.run(con, engine)) == [(4_000_000_000,)]


def test_arithmetic_on_a_widened_column_is_64_bit():
    """Ibis casts no operand of `x + x`: the sum was read at 32 bits, and refused."""
    t = ibis.table(T.schema, name="t")
    x = t.select(x=t.a.cast("int64") + t.b.cast("int64"))
    assert sv.verify(x.select(q=x.x + x.x)).verdict == "proved"


def test_arithmetic_on_a_narrow_column_stays_narrow():
    r = sv.verify("SELECT max(a % b + a) AS q FROM t", tables={"t": T.schema})
    assert r.verdict == "unproved"
    assert "WRAP32" in str(r.errors), r.errors


def bare_arithmetic(node, name, cast=False):
    """Whether a `+`, `-`, `*` or negation of the plan has no cast to a narrow type around it."""
    if isinstance(node, list):
        return any(bare_arithmetic(n, name) for n in node)
    if not isinstance(node, dict):
        return False
    call = node.get("scalarFunction")
    arithmetic = ("add", "subtract", "multiply", "negate")
    if call and not cast and name[call.get("functionReference", 0)] in arithmetic:
        return True
    if (inner := node.get("cast")) and {"i8", "i16", "i32"} & set(inner["type"]):
        return bare_arithmetic(inner["input"], name, cast=True)
    return any(bare_arithmetic(n, name) for n in node.values())


NARROW_IBIS = {
    "-i": lambda t: -t.i,
    "-s": lambda t: -t.s,
    "-a": lambda t: -t.a,
    "-i - 2": lambda t: -t.i - 2,
    "-s - 2": lambda t: -t.s - 2,
    "i + 1": lambda t: t.i + 1,
    "s + 1": lambda t: t.s + 1,
    "i * 2": lambda t: t.i * 2,
    "s * 2": lambda t: t.s * 2,
    "i + i": lambda t: t.i + t.i,
    "s * s": lambda t: t.s * t.s,
    "s + CASE": lambda t: t.s + ibis.cases((t.g > 0, 100), else_=0),
}


@pytest.mark.parametrize("form", NARROW_IBIS)
def test_narrow_arithmetic_of_ibis_keeps_its_check(form):
    """Ibis writes no output type on it. A rule that read every such call at 64 bits took the
    check off 19 recorded plans of these forms, most of which can't overflow, so no run shows it."""
    t = ibis.table(T.schema, name="t")
    plan = sv.verify(t.select(q=NARROW_IBIS[form](t))).internal_plan
    assert plan is not None
    written = json.loads(written_plan(plan))
    assert not bare_arithmetic(written["relations"], function_names(written)), written


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("column", ["a", "s", "i"])
def test_an_ibis_negation_of_a_narrow_column_stops(column, engine):
    """The Ibis front end writes neither a type nor a cast on `-x`: its check comes from the
    column, so only the checker's own text may be read at 64 bits."""
    pytest.importorskip(engine)
    con = sv.connect(engine)
    con.put("t", T)
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.aggregate(q=(-t[column]).max()), on_inferred="ignore")
    with pytest.raises(Exception, match="out of range|conversion|[Oo]verflow"):
        report.run(con, engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(("column", "most"), [("a", 4_000_000_000), ("s", 64_000), ("i", 240)])
def test_an_ibis_sum_of_a_narrow_column_is_wide(column, most, engine):
    """Ibis widens `x + x` by itself, so a query without a cast was wrong too."""
    pytest.importorskip(engine)
    con = sv.connect(engine)
    con.put("t", T)
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.aggregate(q=(t[column] + t[column]).max()))
    assert report.run(con, engine).to_pylist() == [{"q": most}]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_an_ibis_floor_division_is_wide(engine):
    """Ibis's `//` rounds down, another form of the written plan than SQL's (#5552)."""
    pytest.importorskip(engine)
    con = sv.connect(engine)
    con.put("t", T)
    t = ibis.table(T.schema, name="t")
    wide = t.a.cast("int64") // t.b
    kept: Any = ibis.ifelse(t.b < 5, wide, None)
    for q in (wide.max(), kept.max()):
        report = sv.verify(t.aggregate(q=q), requires={"t": [t.b != 0]})
        assert report.run(con, engine).to_pylist() == [{"q": 2**31}]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_narrow_division_keeps_its_check(engine):
    assert outcome("SELECT max(a // b) AS q FROM t", T, engine) == "stops"


@pytest.mark.parametrize("option", ["SILENT", "SATURATE"])
def test_wide_wrapping_arithmetic_wraps_at_64_bits(option):
    """`overflow: SILENT` or `SATURATE`, which only a Substrait plan can state and Polars doesn't
    run (#5552)."""
    plan = json.loads(sv.verify(QUERIES["one-cast"], tables={"t": T.schema}).internal_plan or "")
    names = function_names(plan)
    calls = [c for c in objects(plan) if names.get(c.get("functionReference", -1)) == "add"]
    assert len(calls) == 1
    calls[0]["options"] = [{"name": "overflow", "preference": [option]}]
    con = sv.connect("duckdb")
    con.put("t", T)
    assert rows(run_plan(con, written_plan(json.dumps(plan)), "duckdb")) == [(4_000_000_000,)]


@pytest.mark.parametrize("query", ["SELECT max({}) AS q FROM u", "SELECT DISTINCT {} AS q FROM u"])
@pytest.mark.parametrize("option", ["SILENT", "SATURATE"])
@pytest.mark.parametrize(
    ("expression", "exact"),
    [("a + b", 4 * 10**9), ("m - b", -(2**31) - 2 * 10**9), ("a * b", 4 * 10**18), ("-m", 2**31)],
)
def test_narrow_wrapping_arithmetic_stays_narrow(query, option, expression, exact):
    """#5893: under an aggregate the written call lost its width, and DuckDB wrapped or
    clamped at 64 bits."""
    schema = pa.schema([(c, pa.int32()) for c in "abm"])
    report = sv.verify(query.format(expression), tables={"u": schema}, on_inferred="ignore")
    plan = json.loads(report.internal_plan or "")
    names = function_names(plan)
    arithmetic = ("add", "subtract", "multiply", "negate")
    calls = [c for c in objects(plan) if names.get(c.get("functionReference", -1)) in arithmetic]
    assert len(calls) == 1 and "i32" in calls[0]["outputType"]
    calls[0]["options"] = [{"name": "overflow", "preference": [option]}]
    con = sv.connect("duckdb")
    con.put("u", pa.table({"a": [2 * 10**9], "b": [2 * 10**9], "m": [-(2**31)]}, schema=schema))
    wrapped = (exact + 2**31) % 2**32 - 2**31
    clamped = max(-(2**31), min(2**31 - 1, exact))
    assert rows(run_plan(con, written_plan(json.dumps(plan)), "duckdb")) == [
        (wrapped if option == "SILENT" else clamped,)
    ]


@pytest.mark.parametrize(
    ("name", "digest"),
    [
        ("max", "b5149d1041163556aaa463b99d6ba9711e6dc8eedb4a6fd1793e0a755cd42344"),
        ("group-key", "f4561496dbcb190ba92a8880d41208718a3abf86a0afd26a2834c91a70385722"),
        ("product", "3db07ae6e27c3cf68e27477130901c04601245ceb558331603ba73b6a7e60c1c"),
        ("negated", "d8d8f3f787a3b0865db41133a746f7caf86304b376c20c0c02454c40037d9c17"),
    ],
)
def test_a_stored_view_is_found_and_computed_again(name, digest):
    """The digests sverify 0.12.0 stored: the fix reads the written plan, it doesn't change it,
    so only the entry in `MEANING_CHANGES` has the node computed again."""
    report = sv.verify(QUERIES[name], tables={"t": T.schema})
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert plan_digest(plan, MEANING_CHANGES[:BEFORE_NARROW]) == digest
    assert unseen_changes(digest, plan, "portable") == ("#5543",)


def test_a_stored_ibis_view_is_found_and_computed_again():
    """`x + x` meets #5543 without a cast; the digest is again the one 0.12.0 stored."""
    t = ibis.table(T.schema, name="t")
    plan = sv.verify(t.aggregate(q=(t.a + t.a).max())).internal_plan
    assert plan is not None
    digest = "7df35fd659143625485229e57e705d3f5fd1e23b17da5dd3dd784a48976e58b6"
    assert unseen_changes(digest, written_plan(plan), "portable") == ("#5543",)


WIDE_CONDITIONS = {
    "cast": lambda t: t.a.cast("int64") + t.b.cast("int64") > 3_000_000_000,
    "ibis": lambda t: t.a + t.b > 3_000_000_000,
    "product": lambda t: t.a * t.b > 3_000_000_000,
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("condition", WIDE_CONDITIONS)
def test_a_precondition_on_widened_arithmetic(condition, engine):
    """The checker returns the check's plan in the written form, so it runs as it is (#5559)."""
    pytest.importorskip(engine)
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.select("g"), requires={"t": [WIDE_CONDITIONS[condition]]})
    con = sv.connect(engine)
    con.put("t", T.slice(0, 1))
    assert rows(report.run(con, engine)) == [(1,)]
    con = sv.connect(engine)
    con.put("t", pa.concat_tables([T.slice(0, 1), T.slice(2), T.slice(2)]))
    with pytest.raises(PreconditionError, match=r"2 row\(s\) of t violate"):
        report.run(con, engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_precondition_on_narrow_arithmetic_keeps_its_check(engine):
    pytest.importorskip(engine)
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.select("g"), requires={"t": [lambda t: -t.a < 5]})
    con = sv.connect(engine)
    con.put("t", T.slice(0, 1))
    assert rows(report.run(con, engine)) == [(1,)]
    con = sv.connect(engine)
    con.put("t", T.slice(1, 1))
    with pytest.raises(PreconditionError, match="out of range"):
        report.run(con, engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_margin_check_on_widened_arithmetic(engine):
    """The margin check reads the filter below the sum, widened arithmetic and all (#5559)."""
    pytest.importorskip(engine)
    data = T.append_column("x", pa.array([1.5, 2.5, 3.5]))
    t = ibis.table(data.schema, name="t")
    kept = t.filter(t.a + t.b > -(10**12)).group_by("g").aggregate(s=t.x.sum())
    report = sv.verify(kept.filter(kept.s > 1), requires={"t": [lambda t: t.x >= 0]})
    assert len(report._margin_checks) == 1
    con = sv.connect(engine)
    con.put("t", data)
    assert rows(report.run(con, engine)) == [(1, 4.0), (2, 3.5)]


def test_shards_run_widened_arithmetic():
    """The checker returns the shards' plans in the written form too."""
    pytest.importorskip("polars")
    shards = [{"t": T.slice(0, 1)}, {"t": T.slice(1)}]
    for query, want in (
        (f"SELECT max({WIDE}) AS q FROM t", [(4_000_000_000,)]),
        (f"SELECT {WIDE} AS q FROM t", [(-(2**31) - 1,), (10,), (4_000_000_000,)]),
    ):
        plan = sv.verify(query, tables={"t": T.schema}).internal_plan
        assert plan is not None
        assert rows(run_sharded(plan, shards)) == want


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_run_reads_a_plan_as_written(engine):
    """`engines.run` takes a node's plan; a report's is a front end's, and Ibis states no type on
    narrow arithmetic, so its check is lost there (#5566)."""
    pytest.importorskip(engine)
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.aggregate(q=(-t.s).max()))
    assert report.internal_plan is not None
    con = sv.connect(engine)
    con.put("t", T)
    with pytest.raises(Exception, match="out of range"):
        run(con, written_plan(report.internal_plan), engine)
    assert rows(run(con, report.internal_plan, engine)) == [(2**15,)]


def test_run_sharded_takes_a_front_ends_plan():
    """A plan in the written form stops there, it gives no wrong value (#5566)."""
    pytest.importorskip("polars")
    shards = [{"t": T.slice(0, 1)}, {"t": T.slice(1)}]
    plan = sv.verify(f"SELECT max({WIDE}) AS q FROM t", tables={"t": T.schema}).internal_plan
    assert plan is not None
    assert rows(run_sharded(plan, shards)) == [(4_000_000_000,)]
    with pytest.raises(Exception, match="out of range"):
        run_sharded(written_plan(plan), shards)


#: The table of the digests below, as the releases had it: `i` is a BIGINT there.
STORED = {"t": pa.schema([*T.schema][:-1]).append(pa.field("i", pa.int64()))}
#: The digests that 0.12.0 and 0.12.1 store for these divisions, whose text #5552 moved.
OLD_DIVISIONS = {
    "quotient": "46ef880c13aa6abd27f999f028639765b9572544a68aa8dc26aad91462af63d0",
    "quotient-both-casts": "46ef880c13aa6abd27f999f028639765b9572544a68aa8dc26aad91462af63d0",
    "quotient-of-a-quotient": "0ee08511886b4aa7a7f3b6a71e23ad020fff29fdfdba6cae27c4d39791e1cbdd",
    "quotient-group-key": "60933591c5f058e038108836f682001b6e58a973a677883a889523a67a48fd6a",
    "quotient-window": "45e3a309606144feb9a99cd3e74565239ebd46a79562fa893ca4d081a7179a48",
}


def written(query, tables):
    plan = sv.verify(query, tables=tables).internal_plan
    assert plan is not None
    return written_plan(plan)


@pytest.mark.parametrize("name", OLD_DIVISIONS)
def test_a_stored_division_is_computed_again(name):
    """The text says the width now, so the record holds another plan's digest."""
    plan = written(QUERIES[name], STORED)
    assert unseen_changes(OLD_DIVISIONS[name], plan, "portable") is None


def test_a_stored_ibis_division_is_computed_again():
    t = ibis.table(T.schema, name="t")
    plan = sv.verify(t.aggregate(q=(t.a.cast("int64") // t.b).max())).internal_plan
    assert plan is not None
    digest = "cffa8717f271b56e907d5ddb776fd5c32f7966d783d98d5477dd13e3636de770"
    assert unseen_changes(digest, written_plan(plan), "portable") is None


@pytest.mark.parametrize(
    ("query", "digest"),
    [
        (
            "SELECT max(least(a, b)::BIGINT // b) AS q FROM t",
            "8206dbd32a6d28c4dc396d00da72e27259306b2374d80677ffca681c7ca2841a",
        ),
        (
            "SELECT max(a // b) AS q FROM t",
            "df483040f121d0fc60b1ad876b2cd5a940b38385a6651782848d40afc7563390",
        ),
    ],
)
def test_a_division_whose_text_did_not_move_resumes(query, digest):
    """A narrow one, and one whose operand reads as 64 bits already."""
    assert unseen_changes(digest, written(query, STORED), "portable") == ()


def test_a_division_of_microseconds_resumes():
    """Its casts stand for the timestamps' microseconds, as before #5552."""
    schema = pa.schema([("p", pa.timestamp("us")), ("r", pa.timestamp("us"))])
    plan = written("SELECT epoch_us(p) // epoch_us(r) AS q FROM d", {"d": schema})
    digest = "727c3766a0fbfc1ee156e471d7b5636a8b81052bba4af430f796fbf0e2537a42"
    assert unseen_changes(digest, plan, "portable") == ()


def exported_calls(report):
    """The functions the export of `report` declares, by compound name."""
    plan = json.loads(report.to_substrait())
    return {e["extensionFunction"]["name"] for e in plan["extensions"]}


@pytest.mark.parametrize(
    ("expression", "calls"),
    [
        ("a::BIGINT + b", {"add:i64_i64"}),
        ("a::BIGINT - s", {"subtract:i64_i64"}),
        ("s::BIGINT * i::BIGINT", {"multiply:i64_i64"}),
        ("-(s::BIGINT)", {"negate:i64"}),
    ],
)
def test_an_export_states_the_width_of_arithmetic(expression, calls):
    """The written plan leaves the type out of 64-bit arithmetic: read by its arguments, the
    exported call was narrow, and stopped by its own `overflow: ERROR` (#5557)."""
    data = T.slice(2)
    query = f"SELECT {expression} AS q FROM t"
    plan = sv.verify(query, tables={"t": T.schema}, on_inferred="ignore")
    assert plan.verdict == "proved", plan
    assert exported_calls(plan) >= calls
    con = sv.connect()
    con.put("t", data)
    back = sv.Report.from_substrait(plan.to_substrait())
    assert rows(back.run(con)) == rows(plan.run(con))


@pytest.mark.parametrize(
    ("expression", "calls"),
    [
        ("a + b", {"add:i32_i32"}),
        ("a + s", {"add:i32_i32"}),
        ("-s", {"negate:i16"}),
        ("s::INTEGER + s::INTEGER", {"add:i32_i32"}),
    ],
)
def test_an_export_keeps_arithmetic_at_the_columns_width(expression, calls):
    query = f"SELECT {expression} AS q FROM t"
    report = sv.verify(query, tables={"t": T.schema}, on_inferred="ignore")
    assert exported_calls(report) >= calls


def test_an_export_shifts_left_at_64_bits():
    """SQL has no shift; `3` shifted by 31 leaves 32 bits."""
    t = ibis.table({"s": "int16"}, name="t")
    report = sv.verify(t.select(q=t.s.cast("int64") << 31), counterexamples=0)
    assert report.verdict == "proved", report
    assert "shift_left:i64_i32" in exported_calls(report)
    con = sv.connect()
    con.put("t", pa.table({"s": pa.array([3, -5], pa.int16())}))
    back = sv.Report.from_substrait(report.to_substrait())
    assert rows(back.run(con)) == rows(report.run(con)) == [(-5 << 31,), (3 << 31,)]


# Substrait has no `lead` with a 64-bit offset, which these queries take.
@pytest.mark.parametrize("name", [n for n in QUERIES if not n.startswith("beside-a-window")])
def test_an_export_read_back_gives_the_same_rows(name):
    con = sv.connect()
    con.put("t", T)
    report = _proved(QUERIES[name])
    back = sv.Report.from_substrait(report.to_substrait())
    assert back.verdict == report.verdict
    assert rows(back.run(con)) == rows(report.run(con))


@pytest.mark.parametrize(
    ("source", "quotient", "call"),
    [
        ("t", "a::BIGINT // b", "divide:i64_i64"),
        ("t", "greatest(a, b)::BIGINT // b", "divide:i64_i64"),
        ("t", "(CASE WHEN g > 1 THEN least(a, b) ELSE a END)::BIGINT // b", "divide:i64_i64"),
        ("(SELECT least(a, b) AS x, b FROM t) u", "x::BIGINT // b", "divide:i64_i64"),
        ("t", "a // b", "divide:i32_i32"),
        ("t", "least(a, b) // b", "divide:i32_i32"),
    ],
)
def test_an_exported_division_has_the_width_of_the_query(source, quotient, call):
    """The written plan casts no operand that the checker takes for 64 bits (#5552)."""
    report = sv.verify(
        f"SELECT max({quotient}) AS q FROM {source}",
        tables={"t": T.schema},
        requires={"t": [ibis._.b > 0]},
    )
    assert report.verdict == "proved", report
    assert call in exported_calls(report)
    assert sv.Report.from_substrait(report.to_substrait()).verdict == "proved"


@pytest.mark.parametrize("field", ["f", "g"], ids=["a field", "a field's field"])
def test_an_exported_division_of_a_struct_field(field):
    """The checker takes a struct's field for 64 bits, and a column at its own width."""
    t = ibis.table({"r": "struct<f: int32, s: struct<g: int32>>", "b": "int32"}, "t")
    dividend = t.r.f if field == "f" else t.r.s.g
    q = (dividend.cast("int64") // t.b).max()
    report = sv.verify(t.aggregate(q=q), requires={"t": [t.b > 0]})
    assert report.verdict == "proved", report
    divisions = {c for c in exported_calls(report) if c.startswith("divide:")}
    assert divisions == {"divide:i64_i64"}


@pytest.mark.parametrize("condition", WIDE_CONDITIONS)
def test_an_exported_precondition_on_widened_arithmetic(condition):
    t = ibis.table(T.schema, name="t")
    report = sv.verify(t.select("g"), requires={"t": [WIDE_CONDITIONS[condition]]})
    back = sv.Report.from_substrait(report.to_substrait())
    con = sv.connect()
    con.put("t", T.slice(0, 1))
    assert rows(back.run(con)) == [(1,)]
    con.put("t", T.slice(2))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        back.run(con)
