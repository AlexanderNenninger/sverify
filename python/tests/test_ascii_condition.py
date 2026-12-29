"""The text preconditions of the text black boxes (#1506, D51): one predicate for
the writers' guard (`ascii_text`, `case_differs`; DuckDB's own dialect) and for
the inferred condition `Report.check_inputs` checks, in both of its forms (the
SQL it is counted with, and the Ibis expression shown to the user): ASCII, with
and without the vertical tab, and free of the scalars `UPPER` or `LOWER` raise
on. The reference's `Text.classesDiffer`, `Text.upperRaises` and
`Text.lowerRaises` join them with the Lean side."""

from __future__ import annotations

import duckdb
import ibis
import pytest

import sverify as sv
from _engines import PROFILED
from sverify._text_conditions import text_condition
from sverify.sql.core import ascii_text
from sverify_duckdb.dialect import DuckDBDialect

SAMPLE = [
    "ab",
    "",
    "héllo",
    "ÉCOLE",
    "a\x0bb",
    "\x0b",
    "ß",
    "İ",
    "ΑΣ",
    "tab\there",
    "\U00010d50",
    "\U00010d70",
    None,
]
#: The rows each fact rules out. `é` is neither's: the engines agree on it.
BROKEN = {
    "ascii": {"héllo", "ÉCOLE", "ß", "İ", "ΑΣ", "\U00010d50", "\U00010d70"},
    "plain": {"héllo", "ÉCOLE", "ß", "İ", "ΑΣ", "\U00010d50", "\U00010d70", "a\x0bb", "\x0b"},
    "upper_agreed": {"ß", "\U00010d70"},
    "lower_agreed": {"İ", "ΑΣ", "\U00010d50"},
}


def _guard(fact: str) -> str:
    d = DuckDBDialect("duckdb")
    if fact in ("upper_agreed", "lower_agreed"):
        which = "upper" if fact == "upper_agreed" else "lower"
        return f"(NOT {d.case_differs('"s"', which)})"
    return ascii_text(d, '"s"', fact == "plain")


@pytest.mark.parametrize("fact", ["ascii", "plain", "upper_agreed", "lower_agreed"])
def test_the_guard_and_the_precondition_are_one_predicate(fact):
    con = duckdb.connect()
    con.execute("CREATE TABLE t (s VARCHAR)")
    con.executemany("INSERT INTO t VALUES (?)", [(x,) for x in SAMPLE])

    def rows(where: str) -> set:
        return {r[0] for r in con.sql(f"SELECT s FROM t WHERE {where}").fetchall()}

    cond = text_condition("s", fact)
    # `verify` writes it without an engine (#3396), as DuckDB's dialect writes the guard.
    assert f"({cond.removeprefix('"s" IS NULL OR ')})".strip("()") == _guard(fact).strip("()")
    # The guard raises where the text is outside the fact (NULL passes its CASE); the
    # condition fails on the same rows.
    broken = rows(f"NOT ({cond})")
    assert rows(f"NOT {_guard(fact)}") == broken
    assert broken == BROKEN[fact]
    # The Ibis form the report shows is the same predicate, NULL passing as in SQL.
    t = ibis.memtable({"s": SAMPLE}, schema={"s": "string"})
    shown = eval(cond.text, {"_": ibis._, "ibis": ibis})  # noqa: S307 - the label is Ibis code
    kept = set(t.filter(shown.resolve(t))["s"].to_pyarrow().to_pylist())
    assert kept == set(SAMPLE) - broken


@pytest.mark.parametrize(
    ("sql", "fact"),
    [
        ("SELECT regexp_matches(s, '\\d') AS u FROM r", "plain"),
        ("SELECT s ILIKE 'a%' AS u FROM r", "ascii"),
        ("SELECT upper(s) AS u FROM r", "upper_agreed"),
        ("SELECT lower(s) AS u FROM r", "lower_agreed"),
    ],
)
def test_the_reference_raises_where_the_condition_fails(sql, fact):
    """The third side: `Text.classesDiffer`, `Text.isAscii`, `Text.upperRaises` and
    `Text.lowerRaises` in the checker raise on the sample's rows the condition
    rules out."""
    import json

    from sverify._checker import run_checker
    from sverify._lean_eval import inline_tables
    from test_text import R, connect, plan_of

    con = connect()
    con.create("r", R, [])
    for value in (x for x in SAMPLE if x is not None):
        plan = inline_tables(json.loads(plan_of(con, sql)), {"r": [(value, "x", 1)]})
        code, out, err = run_checker(("--outcomes",), json.dumps(plan))
        # An issue is an error outcome; `ILIKE` and the regular expressions still stop on
        # a panic (D43).
        assert (code == 1 or '"error"' in out) == (value in BROKEN[fact]), (value, out, err)


T = ibis.schema({"s": "string"})
#: A plan, the fact it needs, a value that breaks it and one that does not.
PLANS = [
    ("SELECT upper(s) AS u FROM t", "upper_agreed", "ß", "é"),
    ("SELECT lower(s) AS u FROM t", "lower_agreed", "İ", "é"),
    ("SELECT s ILIKE 'a%' AS u FROM t", "ascii", "é", "c1"),
    ("SELECT regexp_matches(s, '\\d') AS u FROM t", "plain", "é", "c1"),
    ("SELECT regexp_replace(s, '\\d', 'x') AS u FROM t", "plain", "é", "c1"),
]


@pytest.mark.parametrize(("sql", "fact", "bad", "good"), PLANS)
def test_a_plan_with_a_black_box_needs_its_condition_end_to_end(sql, fact, bad, good):
    """Without the condition the plan is not proved and the report names it;
    with it inferred, `Report.run` checks it on the data before anything runs
    (`check_inputs`): the batch with a scalar outside it is refused."""
    import pyarrow as pa

    import sverify as sv
    from sverify.engine import connect, put_table
    from sverify.errors import PreconditionError
    from sverify.report import InferredWarning

    off = sv.verify(sql, tables={"t": T})
    assert off.verdict == sv.Verdict.UNPROVED
    assert ("non-ASCII text" if fact in ("ascii", "plain") else "case mapping") in str(off)
    with pytest.warns(InferredWarning):
        report = sv.verify(sql, tables={"t": T}, on_inferred="warn")
    assert report.verdict == sv.Verdict.PROVED
    assert {c.fact for cs in report._inferred.values() for c in cs if getattr(c, "fact", None)} == {
        fact
    }
    con = connect()
    put_table(con, "t", pa.table({"s": ["ab", bad, None]}))
    with pytest.raises(PreconditionError, match="refused before the run"):
        report.run(con, "duckdb")
    put_table(con, "t", pa.table({"s": ["ab", good, None]}))
    report.run(con, "duckdb")


@pytest.mark.parametrize(
    ("pattern", "facts"),
    [
        (r"[^\x00-\x7f]", ["ascii"]),
        (r"[^\x00-\x7f]|\x0b", ["plain"]),
        # A space inside the pattern is a character: these admit other texts.
        (r"[^\x00-\x7f] ", []),
        (r"[^\x00-\x7f]| \x0b", []),
    ],
)
def test_a_space_inside_the_regex_is_not_squeezed_into_an_ascii_fact(pattern, facts):
    """X10: the declared text fact is read from the pattern as written."""
    from ibis import _

    from sverify.contracts import _declared_text

    got = _declared_text(T, [~_.s.re_search(pattern)])
    assert got == ({"0": facts} if facts else {})


R = ibis.table({"k": "int64", "s": "string", "u": "string"}, name="t")
FACTS = ["ascii", "plain", "upper_agreed", "lower_agreed"]


@pytest.mark.parametrize("fact", FACTS)
def test_a_text_condition_is_read_in_each_way_it_is_written(fact):
    """#6636: on `_`, on a bound table, in a lambda, and as the SQL a report prints."""
    from ibis import _

    from sverify.conditions import outside
    from sverify.contracts import _declared_text

    p = outside(fact)
    sql = str(text_condition("s", fact))
    bare = sql.removeprefix('"s" IS NULL OR ')
    stated = [
        _.s.isnull() | ~_.s.re_search(p),
        ~_.s.re_search(p) | _.s.isnull(),
        ~_.s.re_search(p),
        R.s.isnull() | ~R.s.re_search(p),
        lambda t: t.s.isnull() | ~t.s.re_search(p),
        sql,
        bare,
        sql.replace('"s"', "s"),
        f"({sql})",
    ]
    for c in stated:
        assert _declared_text(R.schema(), [c]) == {"1": [fact]}, c


@pytest.mark.parametrize("fact", FACTS)
def test_a_condition_that_admits_other_text_states_no_fact(fact):
    from ibis import _

    from sverify.conditions import outside
    from sverify.contracts import _declared_text

    p = outside(fact)
    sql = str(text_condition("s", fact))
    stated = [
        _.s.re_search(p),
        _.u.isnull() | ~_.s.re_search(p),
        _.s.isnull() | ~_.s.re_search(p) | (_.k > 0),
        ~_.s.upper().re_search(p),
        ~_.s.re_search(p[:-1]),
        _.missing.isnull(),
        R.mutate(s=R.u).s.isnull() | ~R.mutate(s=R.u).s.re_search(p),
        f"{sql} OR k > 0",
        sql.replace('"s" IS NULL', '"u" IS NULL'),
        sql.replace("NOT", "") if "NOT" in sql else sql.replace("=", "<>"),
    ]
    for c in stated:
        assert _declared_text(R.schema(), [c]) == {}, c


#: Each way to give `verify` the plans of `PLANS`, whose reports suggest the conditions.
GIVEN = {
    "sql": lambda sql, **kw: sv.verify(sql, tables={"t": T}, **kw),
    "ibis": lambda sql, **kw: sv.verify(sv.sql(sql, tables={"t": ibis.table(T, name="t")}), **kw),
}


@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize(("sql", "fact", "bad", "good"), PLANS)
def test_each_condition_that_a_refusal_prints_is_accepted(sql, fact, bad, good, given):
    """#6636: the Ibis code and the SQL of the suggestion, and `Needed.condition`."""
    verify = GIVEN[given]
    off = verify(sql)
    assert off.verdict == sv.Verdict.UNPROVED
    (need,) = off.needs
    assert need.label in str(off) or need.sql in str(off)
    code = eval(need.label, {"_": ibis._})  # noqa: S307 - the label is Ibis code
    for c in (code, need.sql, need.condition):
        assert verify(sql, requires={"t": [c]}).verdict == sv.Verdict.PROVED, c


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("sql", "fact", "bad", "good"), PLANS)
def test_a_text_condition_is_checked_on_each_engine(sql, fact, bad, good, engine):
    """#6636: inferred, and stated in Ibis code or in SQL: a NULL passes, a value outside
    the fact is refused."""
    import pyarrow as pa

    from sverify.engine import connect, put_table
    from sverify.errors import PreconditionError
    from sverify.report import InferredWarning

    pytest.importorskip(f"sverify_{engine}")
    if engine == "spark":
        from spark_session import needs_jvm

        needs_jvm()
    (need,) = sv.verify(sql, tables={"t": T}).needs
    with pytest.warns(InferredWarning):
        reports = [sv.verify(sql, tables={"t": T}, on_inferred="warn")]
    # Its SQL is DuckDB's: `strlen` runs there only.
    stated = [eval(need.label, {"_": ibis._})]  # noqa: S307 - the label is Ibis code
    if engine == "duckdb" or "strlen" not in need.sql:
        stated.append(need.sql)
    for c in stated:
        reports.append(sv.verify(sql, tables={"t": T}, requires={"t": [c]}))
    con = connect()
    for report in reports:
        put_table(con, "t", pa.table({"s": [good, None, ""]}))
        assert report.run(con, engine).num_rows == 3
        put_table(con, "t", pa.table({"s": [good, bad, None]}))
        with pytest.raises(PreconditionError):
            report.run(con, engine)


def test_a_column_named_like_an_expression_is_read_only_in_quotes():
    from sverify.contracts import _declared_text

    names = ["s", "upper(s)", "a b", 'q"t', "null"]
    schema = ibis.schema(dict.fromkeys(names, "string"))
    for i, name in enumerate(schema.keys()):
        assert _declared_text(schema, [str(text_condition(name, "ascii"))]) == {str(i): ["ascii"]}
    for expr in ("upper(s)", "ab", "null"):
        assert (
            _declared_text(schema, [f"{expr} IS NULL OR (strlen({expr}) = length({expr}))"]) == {}
        )


def test_a_stated_text_condition_is_not_exported():
    """Substrait has no regular expression, so no export has to say what one states."""
    from sverify.errors import SverifyError

    for c in (~R.s.re_search(r"[^\x00-\x7f]"), "strlen(s) = length(s)"):
        report = sv.verify(R.select("s"), requires={"t": [c]})
        assert report.verdict == sv.Verdict.PROVED
        with pytest.raises(SverifyError, match="not a function of Substrait"):
            report.to_substrait()


ASCII = "strlen(s) = length(s)"
PLAIN = f"({ASCII}) AND NOT (s LIKE '%\x0b%')"


@pytest.mark.parametrize("nulls", ["", "s IS NULL OR "])
@pytest.mark.parametrize("cond", [ASCII, PLAIN], ids=["ascii", "plain"])
def test_a_text_condition_still_proves_the_same_postcondition(cond, nulls):
    """The checker reads the condition as it was written: it can evaluate `strlen`, and
    no pattern with an escape such as `\\x00`."""
    c = f"{nulls}({cond})"
    for q in ("SELECT s FROM t", sv.sql("SELECT s FROM t", tables={"t": R}), R.select("s")):
        report = sv.verify(q, tables={"t": R.schema()}, requires={"t": [c]}, ensures=[c])
        assert [e.proved for e in report.ensures] == [True], q
    kept = sv.sql(f"SELECT s FROM t WHERE {c}", tables={"t": R})
    assert [e.proved for e in sv.verify(kept, ensures=[c]).ensures] == [True]


def test_a_length_condition_on_a_number_is_refused_for_what_it_is():
    from sverify.errors import SverifyError

    with pytest.raises(SverifyError, match="strlen of a int64"):
        sv.verify(
            "SELECT k FROM t", tables={"t": R.schema()}, requires={"t": ["strlen(k) = length(k)"]}
        )


@pytest.mark.parametrize("fact", ["ascii", "upper_agreed"])
def test_an_unquoted_name_states_a_fact_only_where_its_condition_reads_the_column(fact):
    """`null IS NULL OR ...` holds of every row, whatever the column `null` has: the condition
    is planned as SQL reads it. Asked of each keyword of DuckDB and some of its other names."""
    import duckdb

    from sverify._plugins import SQL_DIALECT, lift_sql
    from sverify._unsupported import SverifyError
    from sverify.contracts import _declared_text

    def plan(cond, schema):
        try:
            query = f"SELECT ({cond}) AS c FROM t"
            return lift_sql(SQL_DIALECT, query, {"t": schema}, "portable").plan
        except SverifyError:
            return None  # `verify` refuses the condition

    with duckdb.connect() as con:
        keywords = con.execute("SELECT keyword_name FROM duckdb_keywords()").fetchall()
    names = {k for (k,) in keywords} | {"NULL", "True", "rowid", "today", "nan", "é", "t", "c"}
    told = set()
    for name in sorted(names):
        schema = ibis.schema({name: "string"})
        quoted = str(text_condition(name, fact))
        bare = quoted.replace(f'"{name}"', name)
        if _declared_text(schema, [bare]):
            told.add(name)
            assert (p := plan(bare, schema)) is None or p == plan(quoted, schema), name
    assert {"t", "é", "rowid"} <= told
    assert not {"null", "NULL", "true", "True", "current_date"} & told


def test_a_condition_on_the_constant_null_proves_nothing_of_a_column_named_null():
    schema = ibis.schema({"null": "string"})
    sql = str(text_condition("null", "upper_agreed"))
    given = {
        c: sv.verify('SELECT upper("null") AS o FROM t', tables={"t": schema}, requires={"t": [c]})
        for c in (sql, sql.replace('"null"', "null"))
    }
    assert [r.verdict for r in given.values()] == [sv.Verdict.PROVED, sv.Verdict.UNPROVED]
