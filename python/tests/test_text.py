"""String functions, and the regular expressions that certainly compile.

* Lean's semantics of `substring`, `strpos`, `starts_with`, `ends_with`,
  `btrim`/`ltrim`/`rtrim`, `||`, `character_length` and `LIKE` with a
  backslash escape agrees with DuckDB, the oracle (`core/Sverify/Core/Text.lean`);
  Polars and DuckDB, which run the plan Lean writes, give Lean's rows. `UPPER` and
  `LOWER` map each scalar as the engines agree and raise where they differ (D51:
  `test_case_mapping.py`). Regular expressions are black boxes in Lean pinned to
  Rust's strings and agree with DuckDB on the alphabet drawn here.
* Polars and DuckDB give Lean's rows of `repeat`, `reverse`, `replace`,
  `ascii` and `levenshtein` (#49) on Rust's edge cases: negative counts,
  empty patterns, combining marks. DuckDB's own functions count bytes or
  grapheme clusters there, so only `replace` has DuckDB as its oracle.
  `ILIKE`, a black box, gives Lean's rows on ASCII text; on other text,
  where Polars folds case as the `regex` crate does, no oracle computes
  the reference.
* Every pattern `Text.simpleRegex` accepts compiles in DuckDB and in Polars:
  this tests the trusted part of the "invalid regular expression" check
  (Lean's evaluator of regular expressions: `test_regex.py`).
* Contracts see through the black boxes as far as they can.
"""

import json
from typing import Any, cast

import ibis
import ibis.expr.types as ir
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _snowflake import needs_snowflake
from sverify._checker import run_checker
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify._unsupported import UnsupportedError
from sverify.engine import (
    connect,
    put_table,
    run_plan,
    substrait_json,
    written_plan,
)
from sverify.ibis_substrait import to_substrait_json
from sverify.testing import canonical, duckdb_ibis, duckdb_sql

R = ibis.schema({"s": "string", "t": "string", "a": "int64"})

QUERIES = [
    "SELECT substring(s, a, 2) AS x, substring(s, a) AS y, substring(s, a, 0) AS z FROM r",
    "SELECT strpos(s, t) AS p, starts_with(s, t) AS b, ends_with(s, t) AS e FROM r",
    "SELECT s LIKE t AS l, s LIKE 'a%' AS m, s LIKE '_\\%%' AS n FROM r",
    "SELECT btrim(s, t) AS b, ltrim(s, t) AS l, rtrim(s, t) AS r, btrim(s) AS w FROM r",
    "SELECT s || t AS c, character_length(s) AS n FROM r",
    # Order: strings by code point (UTF-8 byte order), booleans `FALSE < TRUE` (#1492).
    "SELECT s < t AS a, s > t AS b, s BETWEEN 'a' AND t AS c FROM r",
    "SELECT greatest(s, t) AS g, least(s, t) AS l FROM r",
    "SELECT (a > 1) < (a > 3) AS x, greatest(a > 1, a > 3) AS y, least(a > 1, a > 3) AS z FROM r",
    # The case mapping the engines agree on (D51); `é` is in it.
    "SELECT upper(s) AS u, lower(t) AS l FROM r",
]
ORDER_QUERIES = QUERIES[-4:-1]

text = st.one_of(st.none(), st.text(alphabet='ab %_\\é,"', max_size=6))

#: The plans of the queries whose text DuckDB's SQL reads otherwise than the
#: model: `btrim` is DuckDB's `trim`; LIKE with a column pattern or a
#: backslash escape, and regular expressions, are written in Ibis.
PLANS: dict[str, Any] = {
    QUERIES[2]: lambda r: r.select(l=r.s.like(r.t), m=r.s.like("a%"), n=r.s.like("_\\%%")),
    QUERIES[3]: "SELECT trim(s, t) AS b, ltrim(s, t) AS l, rtrim(s, t) AS r, trim(s) AS w FROM r",
}


#: DuckDB's SQL for the queries whose oracle text differs from the plan's:
#: DuckDB's LIKE has no escape character unless one is named.
ORACLE_SQL = {
    QUERIES[2]: "SELECT s LIKE t ESCAPE '\\' AS l, s LIKE 'a%' AS m,"
    " s LIKE '_\\%%' ESCAPE '\\' AS n FROM r",
}


def ends_in_escape(pattern: str | None) -> bool:
    """A pattern ending in an unpaired backslash, which DuckDB's `ESCAPE`
    rejects."""
    return pattern is not None and (len(pattern) - len(pattern.rstrip("\\"))) % 2 == 1


def oracle(con, sql: str) -> list[tuple]:
    """DuckDB's rows of `sql`: its own SQL (`ORACLE_SQL`), or Ibis's DuckDB
    SQL for the queries written in Ibis."""
    source = ORACLE_SQL.get(sql) or PLANS.get(sql, sql)
    if callable(source):
        out = duckdb_ibis(con, source(ibis.table(R, name="r")))
    else:
        out = duckdb_sql(con, source)
    return [tuple(x.values()) for x in out.to_pylist()]


def plan_of(con, sql: str) -> str:
    """The plan of a query here: the lift's of its DuckDB SQL, or the Ibis
    producer's where DuckDB's SQL reads it otherwise (`PLANS`)."""
    source = PLANS.get(sql, sql)
    if callable(source):
        return to_substrait_json(source(con.table("r")))
    return substrait_json(con, source, semantics="duckdb")


@pytest.mark.parametrize("sql", QUERIES)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(text, text, st.one_of(st.none(), st.integers(-3, 8))), max_size=6))
def test_string_semantics_match_the_oracle(sql, rows):
    if sql in ORACLE_SQL:
        rows = [r for r in rows if not ends_in_escape(r[1])]
    con = connect()
    con.create("r", R, rows)
    expected = oracle(con, sql)
    plan = inline_tables(json.loads(plan_of(con, sql)), {"r": rows})
    assert canonical(lean_values(json.dumps(plan))) == canonical(expected)


#: Black boxes in Lean: only the engines are compared.
BLACK_BOXES = ["regular expressions"]
PLANS[BLACK_BOXES[0]] = lambda r: r.select(
    x=r.s.re_search("^a"), y=r.s.re_search("(a)(b|%)"), z=r.t.re_search("é.")
)


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
@pytest.mark.parametrize("sql", QUERIES + BLACK_BOXES)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(text, text, st.one_of(st.none(), st.integers(-3, 8))), max_size=6))
def test_engines_match_the_oracle(engine, sql, rows):
    """The engines give Lean's rows, or DuckDB's for Lean's black boxes."""
    con = connect()
    con.create("r", R, rows)
    expected = canonical(oracle(con, sql)) if sql in BLACK_BOXES else lean_rows(con, sql, rows)
    plan = written_plan(plan_of(con, sql))
    if engine == "polars" and sql == QUERIES[2]:
        # A pattern per row has no exact native form on Polars (#1270).
        with pytest.raises(UnsupportedError, match="LIKE with a pattern"):
            run_plan(con, plan, engine)
        return
    got = run_plan(con, plan, engine)
    assert canonical(tuple(x.values()) for x in got.to_pylist()) == expected


#: Edge cases of #49: combining marks, which `reverse` moves (Rust reverses
#: characters, DuckDB grapheme clusters).
marked = st.one_of(st.none(), st.text(alphabet="ab %\u0301é", max_size=6))
counts = st.one_of(st.none(), st.integers(-2, 3))
#: Engines that compute these as Rust does on ASCII text only raise on others.
ASCII_IN_DUCKDB = "SELECT repeat(s, a) AS r, reverse(s) AS v, ascii(t) AS c FROM r"
# DuckDB reverses grapheme clusters, and the lift reads no `ascii` or
# `levenshtein`: in Ibis.
PLANS[ASCII_IN_DUCKDB] = lambda r: r.select(r=r.s.repeat(r.a), v=r.s.reverse(), c=r.t.ascii_str())
#: Polars has no `levenshtein` and refuses it (#1270).
LEVENSHTEIN = "SELECT levenshtein(s, t) AS d FROM r"
PLANS[LEVENSHTEIN] = lambda r: r.select(d=r.s.levenshtein(r.t))
REPLACE = (
    "SELECT replace(s, 'a', 'xy') AS p, replace(s, 'é', '') AS e, replace(s, ' ', '') AS t FROM r"
)
EMPTY_PATTERN = "SELECT replace(s, '', '-') AS q FROM r"


def lean_rows(con, sql: str, rows: list[tuple]) -> list:
    plan = inline_tables(json.loads(plan_of(con, sql)), {"r": rows})
    return canonical(lean_values(json.dumps(plan)))


@pytest.mark.parametrize(
    "sql",
    ["SELECT s ILIKE 'a%' AS u FROM r"],
)
def test_the_reference_does_not_evaluate_non_ascii_ilike(sql):
    """D43: the reference answers non-ASCII text with an error, and the
    checker prints it (exit 1) instead of stopping on a Lean `panic!` (#1506)."""
    con = connect()
    con.create("r", R, [])
    plan = inline_tables(json.loads(plan_of(con, sql)), {"r": [("é", "x", 1)]})
    code, _, err = run_checker((), json.dumps(plan))
    assert code == 1
    assert "of non-ASCII text is not evaluated in Lean" in err
    assert "PANIC" not in err


@pytest.mark.parametrize("sql", [ASCII_IN_DUCKDB, LEVENSHTEIN, REPLACE, EMPTY_PATTERN])
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(marked, marked, counts), max_size=6))
def test_repeat_reverse_replace_match_the_reference(sql, rows):
    """Polars and DuckDB give Lean's rows. DuckDB is the oracle of `replace`
    (an empty pattern matches nowhere, D44); its own
    `repeat`, `reverse`, `ascii` and `levenshtein` count bytes or grapheme
    clusters, so there Lean, the reference, stands alone (#1138)."""
    con = connect()
    con.create("r", R, rows)
    try:
        expected = lean_rows(con, sql, rows)
    except LeanRaised:
        # The reference raises on non-ASCII text (`Issue.nonAscii`).
        expected = None
    if sql in (REPLACE, EMPTY_PATTERN):
        assert canonical(oracle(con, sql)) == expected
    plan = written_plan(plan_of(con, sql))
    if sql == LEVENSHTEIN:
        with pytest.raises(UnsupportedError, match="no levenshtein"):
            run_plan(con, plan, "polars")
    elif expected is not None:
        got = run_plan(con, plan, "polars").to_pylist()
        assert canonical(tuple(x.values()) for x in got) == expected
    non_ascii = any(not v.isascii() for r in rows for v in r[:2] if isinstance(v, str))
    if sql == LEVENSHTEIN:
        # DuckDB's guard reads `s || t`, NULL where either is: only rows with
        # both raise.
        non_ascii = any(
            not (r[0] + r[1]).isascii() for r in rows if r[0] is not None and r[1] is not None
        )
    if expected is None:
        assert sql in (ASCII_IN_DUCKDB, LEVENSHTEIN) and non_ascii
    if sql in (ASCII_IN_DUCKDB, LEVENSHTEIN) and non_ascii:
        with pytest.raises(Exception, match="non-ASCII text differs between engines"):
            run_plan(con, plan, "duckdb")
    else:
        got = run_plan(con, plan, "duckdb")
        assert canonical(tuple(x.values()) for x in got.to_pylist()) == expected


ILIKE = "SELECT s ILIKE t AS i, s ILIKE 'A%b_' AS j, s NOT ILIKE '%\\%' AS k FROM r"
# A column pattern and a backslash escape: in Ibis.
PLANS[ILIKE] = lambda r: r.select(i=r.s.ilike(r.t), j=r.s.ilike("A%b_"), k=~r.s.ilike("%\\%"))
#: Letters whose case folding is not ASCII's: `'ſ' ILIKE 's'`, `'K' ILIKE 'k'`.
folded = st.one_of(st.none(), st.text(alphabet="aAbB%_\\sſKkÉé", max_size=5))


@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(folded, folded, st.none()), max_size=6))
def test_ilike_matches_the_reference(rows):
    """On ASCII text Polars and DuckDB give Lean's rows. Lean evaluates no
    case folding beyond ASCII and DuckDB's differs from the `regex` crate's,
    so on other text Polars runs with no oracle (#1138)."""
    con = connect()
    con.create("r", R, rows)
    plan = written_plan(plan_of(con, ILIKE))
    # `s ILIKE t`, a pattern per row, has no exact native form on Polars (#1270).
    with pytest.raises(UnsupportedError, match="ILIKE with a pattern"):
        run_plan(con, plan, "polars")
    ascii = all(v.isascii() for r in rows for v in r[:2] if isinstance(v, str))
    if not ascii:
        return
    expected = lean_rows(con, ILIKE, rows)
    try:
        got = run_plan(con, plan, "duckdb")
    except Exception as e:  # noqa: BLE001 - DuckDB's error type
        assert not ascii and "non-ASCII text differs between engines" in str(e)
    else:
        assert canonical(tuple(x.values()) for x in got.to_pylist()) == expected


def test_repeat_beyond_two_gigabytes_fails_everywhere():
    """`Text.repeatFits`: the plans Lean writes fail on a result of more than
    2³¹ - 1 bytes; `repeat` of a constant string by a bounded count is proved
    not to."""
    con = connect()
    rows = [("é", "", 2**30)]
    con.create("r", R, rows)
    sql = "SELECT repeat(s, a) AS r FROM r"
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    with pytest.raises(Exception, match="repeat beyond 2\\^31 - 1 bytes"):
        run_plan(con, plan, "duckdb")
    with pytest.raises(Exception, match="repeat beyond 2\\^31 - 1 bytes"):
        run_plan(con, plan, "polars")
    assert errors(T.select(x=T.name.repeat(T.n))) == ["overflow"]
    assert errors(T.select(x=T.name.lpad(10, "ab"))) == []
    e = cast(ir.StringValue, ibis.literal("é"))
    report = sv.verify(T.select(x=e.repeat(T.n)), requires={"t": [_.n <= 2**30]}, on_inferred="off")
    assert [i.kind for i in report.errors] == ["overflow"]
    report = sv.verify(T.select(x=e.repeat(T.n)), requires={"t": [_.n < 2**30]}, on_inferred="off")
    assert report.errors == []


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
def test_the_text_guards_read_the_counts_as_written(engine, request):
    """#4492: `Text.substrInRange` of the offset as written, a zero length
    included (Y32), and of a non-NULL string only; `Text.repeatFits` of a
    count clamped to [0, 2^31] before the product (Y33), and no count past
    the bound for the engine's own repeat (Y34)."""
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    sch = ibis.schema({"i": "int64", "s": "string", "a": "int64"})

    def rows(sql, data):
        con = connect()
        con.create("u", sch, data)
        plan = written_plan(substrait_json(con, sql))
        return sorted(tuple(r.values()) for r in run_plan(con, plan, target).to_pylist())

    sub = "SELECT i, substring(s, a, 0) AS r FROM u"
    assert rows(sub, [(0, "abc", 2**32 - 1), (1, None, 2**32)]) == [(0, ""), (1, None)]
    with pytest.raises(Exception, match="substring offset outside of supported range"):
        rows(sub, [(0, "abc", 2**32)])
    rep = "SELECT i, repeat(s, a) AS r FROM u"
    assert rows(rep, [(0, "ab", -(2**62) - 1), (1, "", 2**31), (2, "x", 2)]) == [
        (0, ""),
        (1, ""),
        (2, "xx"),
    ]


def test_translate_is_refused():
    """`translate` is not modelled: engines differ on what a character is
    (DataFusion's translates grapheme clusters: `translate('e\u0301e', 'e',
    'x')` is `'e\u0301x'`)."""
    with pytest.raises(ValueError, match="translate is not modelled yet"):
        sv.verify(T.select(x=T.name.translate("e", "x")))


T = ibis.table({"name": "string", "n": "int64"}, name="t")


ASCII_NAME = ~_.name.re_search(r"[^\x00-\x7f]")  # the condition D43's guards ask for


def errors(expr) -> list[str]:
    return [i.kind for i in sv.verify(expr, on_inferred="off").errors]


@given(
    pattern=st.text(alphabet="ab.^$*+?|()[]{}\\-,0123dws", max_size=10)
    | st.from_regex(r"\^?[a-c.]*(\[a-c\]|\\d|\(a\|b\))?[*+?]?\$?", fullmatch=True)
)
@settings(max_examples=40, deadline=None)
def test_patterns_said_to_compile_do(pattern):
    if errors(T.filter(T.name.re_search(pattern))):
        return
    con = connect()
    put_table(con, "t", pa.table({"name": ["abc"], "n": [1]}))
    expr = T.filter(T.name.re_search(pattern))
    duckdb_ibis(con, expr)
    run_plan(con, written_plan(to_substrait_json(expr)), "polars")


def test_regex_checks():
    # `\d` is Unicode on some engines: the class needs ASCII text (D43).
    assert errors(T.filter(T.name.re_search(r"^\d{4}-[a-z]+$"))) == ["non-ASCII text"]
    plain_name = ~_.name.re_search(r"[^\x00-\x7f]|\x0b")  # ASCII without a vertical tab
    report = sv.verify(T.filter(T.name.re_search(r"^\d{4}-[a-z]+$")), requires=[plain_name])
    assert not report.errors, str(report)
    assert errors(T.filter(T.name.re_search("(?i)abc"))) == ["invalid regular expression"]
    assert errors(T.filter(T.name.re_search("a("))) == ["invalid regular expression"]


def test_a_dash_at_the_edge_of_a_class_is_read():
    """`[a-z0-9-]` reaches the checker as `[a-z0-9\\-]`, from Ibis as from
    SQL (#4656)."""
    slug = _.name.re_search("^[a-z0-9-]+$")
    kept = T.filter(slug)
    assert sv.verify(kept, ensures=[slug]).verdict == sv.Verdict.PROVED
    assert sv.verify(kept, ensures=["regexp_matches(name, '^[a-z0-9-]+$')"]).verdict == sv.Verdict.PROVED
    assert not errors(T.select(x=T.name.re_extract("([-a-z]+)", 1)))
    assert not errors(T.select(x=T.name.re_replace("[^a-z-]", "")))


def test_string_contracts():
    report = sv.verify(
        T.filter(T.name.notnull()).select(
            n=T.name.length(), p=T.name.find("a"), u=T.name.upper(), b=T.name.startswith("x")
        ),
        requires=[ASCII_NAME],
        ensures=[_.n >= 0, _.p >= -1, _.u.notnull(), _.b.notnull()],
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    report = sv.verify(
        T.filter(T.name.notnull()).select(
            a=T.name.ascii_str(),
            d=T.name.levenshtein("x"),
            r=T.name.reverse(),
            p=T.name.lpad(4, "-"),
            i=T.name.ilike("a%"),
        ),
        requires=[ASCII_NAME],
        ensures=[_.a >= 0, _.d >= 0, _.r.notnull(), _.p.notnull(), _.i.notnull()],
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)


def test_negative_substring_length_is_rejected():
    with pytest.raises(ValueError, match="negative (substring )?length"):
        sv.verify("SELECT substring(name, 1, -1) AS x FROM t", tables={"t": T})


@pytest.mark.parametrize("engine", ["polars", "duckdb", "spark"])
@pytest.mark.parametrize("sql", ORDER_QUERIES)
def test_strings_order_by_code_point(engine, sql):
    """`U+FFFF` is below `U+1F600` by code point and above it by UTF-16
    code unit: the engines order as the model does, with no collation."""
    rows = [("\uffff", "\U0001f600", 2), ("\U0001f600", "\uffff", 4), ("é", "z", 0), (None, "a", 1)]
    con = connect()
    con.create("r", R, rows)
    expected = lean_rows(con, sql, rows)
    got = run_plan(con, written_plan(plan_of(con, sql)), engine)
    assert canonical(tuple(x.values()) for x in got.to_pylist()) == expected


@needs_snowflake
@pytest.mark.parametrize("sql", ORDER_QUERIES)
def test_dialects_without_an_order_fact_refuse_text_order(sql):
    """Only a dialect with a fact on string and boolean order writes it
    (`Dialect.orders_text`: duckdb-string-order, spark-string-order); Snowflake
    refuses until it has one."""
    from _snowflake import SNOWFLAKE
    from sverify.sql import to_sql

    con = connect()
    con.create("r", R, [("a", "b", 1)])
    plan = json.loads(plan_of(con, sql))
    with pytest.raises(UnsupportedError, match="ordering comparisons of (str|bool) values"):
        to_sql(plan, SNOWFLAKE)


@pytest.mark.parametrize("flags", [("--outcomes",), ("--eval-choices",), ("--rows",)])
def test_every_mode_refuses_a_panic(flags):
    """A panic in Lean's evaluator is a refusal in each mode that evaluates
    rows, not a placeholder in the answer (R6): `--outcomes`, which the
    engine-fact probes compare against, included."""
    con = connect()
    rows = [("Straße", "abc", 1)]
    con.create("r", R, rows)
    plan = inline_tables(json.loads(plan_of(con, "SELECT s ILIKE 'a%' AS u FROM r")), {"r": rows})
    code, out, err = run_checker(flags, json.dumps(plan))
    assert code != 0 and out == ""
    assert "rows not evaluated: ILIKE of non-ASCII text" in err
