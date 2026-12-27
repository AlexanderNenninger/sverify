"""The operands of a join's `AND` that need no guard (#5467): `plan_json.join_condition` leaves a
chain of them eager, and the SQL writer their equality a key (`_never_raises`), so that a join on
two keys is hashed on both."""

import json
import re

import duckdb
import pytest

import sverify as sv
from sverify.plan_json import _KEY_FUNCTIONS, _PLAIN_FUNCTIONS
from sverify.sql.core._base import _NEVER_RAISE
from sverify.testing import canonical

TYPES = {"f": "boolean", "i": "int64", "s": "string", "x": "float64"}
#: Each operand on a table `{0}`, with its names in a plan and in the writer.
OPERANDS = {
    "trim({0}.s)": ("btrim", "trim"),
    "ltrim({0}.s)": ("ltrim", "trim"),
    "rtrim({0}.s)": ("rtrim", "trim"),
    "{0}.s || 'x'": ("str_concat", "concat"),
    "length({0}.s)": ("character_length", "length"),
    "replace({0}.s, 'a', 'b')": ("replace", "replace"),
    "coalesce({0}.i, 0)": ("coalesce", None),
    "nullif({0}.i, 0)": ("nullif", None),
    "CAST({0}.i AS DOUBLE)": (None, "itof"),
    "CAST({0}.i AS VARCHAR)": (None, "itos"),
}
EXTREMES = """SELECT * FROM (VALUES
    (true, 9223372036854775807::BIGINT, 'İa ', 1.7976931348623157e308::DOUBLE),
    (true, (-9223372036854775808)::BIGINT, '', 'nan'::DOUBLE),
    (false, 0, NULL, 'infinity'::DOUBLE),
    (NULL, NULL, '  a', -0.0)) v(f, i, s, x)"""


def guarded(report: sv.Report) -> bool:
    """Whether the plan's relations call `sverify_and`, by its reference in the declarations."""
    assert report.internal_plan is not None
    plan = json.loads(report.internal_plan)
    declared = [e["extensionFunction"] for e in plan["extensions"]]
    refs = {f["functionAnchor"] for f in declared if f["name"].startswith("sverify_and")}
    found = re.findall(r'"functionReference": (\d+)', json.dumps(plan["relations"]))
    return not refs.isdisjoint(map(int, found))


def test_every_function_without_an_issue_is_run_here():
    assert {plan for plan, _ in OPERANDS.values() if plan} == _KEY_FUNCTIONS - _PLAIN_FUNCTIONS
    assert {op for _, op in OPERANDS.values() if op} == _NEVER_RAISE


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("operand", OPERANDS)
def test_a_second_key_of_a_function_is_hashed(operand, semantics):
    """The report states no precondition, the values are DuckDB's own on the types' extremes, and
    DuckDB joins on both keys."""
    key = f"{operand.format('t')} = {operand.format('u')}"
    query = f"SELECT t.i, u.i AS k FROM t JOIN u ON t.f = u.f AND {key}"
    report = sv.verify(query, tables={"t": TYPES, "u": TYPES}, semantics=semantics)
    assert report.verdict is sv.Verdict.PROVED and not report.needs and not report.assumed
    db = duckdb.connect()
    for name in ("t", "u"):
        db.execute(f"CREATE TABLE {name} AS {EXTREMES}")
    sql = report.to_sql("duckdb")
    assert canonical(db.execute(sql).fetchall()) == canonical(db.execute(query).fetchall())
    [on] = re.findall(r" ON (.*?)\) AS s\d+\)? AS s\d+", sql) or [sql]
    assert "THEN TRUE ELSE FALSE END" not in on and not guarded(report), on


@pytest.mark.parametrize(
    "operand",
    ["CAST(s AS DOUBLE) = 1", "10 // i = 1", "i + i = 2", "upper(s) = 'A'", "sqrt(x) = 1"],
)
def test_an_operand_that_can_raise_stays_behind_its_guard(operand):
    """`x = 0 AND …` proves what the guard rules out, so the chain is still lifted."""
    query = f"SELECT t.i FROM t JOIN (SELECT f AS g FROM t) u ON f = g AND {operand}"
    assert guarded(sv.verify(query, tables={"t": TYPES}))


@pytest.mark.parametrize("operand", OPERANDS)
def test_a_filter_keeps_its_guards(operand):
    """The digest of a stored node's plan rests on them: without them a node that filters on such
    a function would be computed again, and one with final buckets would stop."""
    query = f"SELECT i FROM t WHERE f AND {operand.format('t')} = {operand.format('t')}"
    assert guarded(sv.verify(query, tables={"t": TYPES}))


@pytest.mark.parametrize("negated", ["", "NOT "])
def test_the_second_key_of_an_exists_is_hashed(negated):
    query = f"""SELECT i FROM t WHERE {negated}EXISTS (
        SELECT 1 FROM u WHERE t.f = u.f AND trim(t.s) = trim(u.s))"""
    report = sv.verify(query, tables={"t": TYPES, "u": TYPES})
    assert report.verdict is sv.Verdict.PROVED and not guarded(report)


def test_a_guard_still_proves_the_operand_after_it():
    guarded = "SELECT i FROM t WHERE i <> 0 AND length(s) > 1 AND 10 // i = 1"
    assert sv.verify(guarded, tables={"t": TYPES}).verdict is sv.Verdict.PROVED
