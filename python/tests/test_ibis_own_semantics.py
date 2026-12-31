"""What an Ibis expression means under an engine's own semantics (ruling 680, #6796): the
portable semantics' functions, except where the producer has a rule for that engine."""

import ast
import json
import math
from pathlib import Path

import ibis
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import ibis_substrait
from sverify.errors import UnverifiedRunError

pytestmark = pytest.mark.backend("duckdb")

INF = math.inf
#: Groups with both infinities (alone, with a NULL, with a NaN), with one, and of a NULL.
ROWS = [(1, INF), (1, -INF), (2, INF), (2, -INF), (2, None), (3, INF), (3, -INF), (3, math.nan)]
ROWS += [(4, INF), (4, 1.0), (5, None)]


def _table(rows):
    con = sv.connect("duckdb")
    con.create("t", ibis.schema({"k": "int64", "x": "float64"}), rows)
    return con, con.table("t")


@pytest.mark.parametrize(("sql", "method"), [("sum", "sum"), ("avg", "mean")])
def test_a_sum_of_both_infinities_is_nan_in_sql_and_an_error_in_ibis(sql, method):
    con, t = _table(ROWS)
    query = f"SELECT k, {sql}(x) AS s FROM t GROUP BY k"
    report = sv.verify(query, tables={"t": t}, semantics="duckdb", on_inferred="ignore")
    assert report.errors == []
    got = report.run(con, "duckdb").to_pydict()
    got = {k: str(v) for k, v in zip(got["k"], got["s"], strict=True)}
    assert got == {1: "nan", 2: "nan", 3: "nan", 4: "inf", 5: "None"}
    for semantics in ("portable", "duckdb"):
        expr = t.group_by("k").aggregate(s=getattr(t.x, method)())
        report = sv.verify(expr, semantics=semantics, on_inferred="ignore")
        assert [str(e) for e in report.errors] == [f"domain error: {method}(x)"]
        with pytest.raises(UnverifiedRunError):
            report.run(con, "duckdb")
        with pytest.raises(Exception, match="domain error"):
            report.run(con, "duckdb", unverified=True)


def test_an_ibis_sum_without_both_infinities_runs_under_duckdbs_semantics():
    con, t = _table(ROWS[8:])
    expr = t.group_by("k").aggregate(s=t.x.sum())
    out = sv.verify(expr, semantics="duckdb", on_inferred="ignore").run(
        con, "duckdb", unverified=True
    )
    assert dict(zip(*out.select(["k", "s"]).to_pydict().values(), strict=True)) == {4: INF, 5: None}


#: Each function that asks for the plan's semantics, and what the docs say of its rule. A SQL
#: step on an Ibis table is read in the dialect: no rule for an Ibis expression.
RULES = {
    "_floors": "`//` of integers and every `%` floor",
    "logical": "an operand of `&` or `|` doesn't guard the ones after it",
    "_backend_sql": None,
}


@needs_repo
def test_the_docs_list_each_rule_the_producer_has_for_an_engine():
    package = Path(ibis_substrait.__file__).parent
    found = {
        f.name
        for path in (*package.glob("*.py"), package.parent / "plan_json.py")
        for f in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(f, ast.FunctionDef)
        for call in ast.walk(f)
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "semantics"
    }
    assert found == set(RULES)
    docs = (ROOT / "docs" / "portable-semantics.md").read_text(encoding="utf-8")
    section = " ".join(docs.split("### The Ibis frontend")[1].split("\n### ")[0].split())
    for rule in filter(None, RULES.values()):
        assert rule in section


def test_an_and_guards_nothing_under_duckdbs_semantics():
    t = ibis.table({"y": "int64"}, name="t")
    expr = t.filter((t.y != 0) & (10 % t.y > 1))
    guarded = {
        s: "sverify_and" in json.dumps(ibis_substrait.to_substrait(expr, s))
        for s in ("portable", "duckdb")
    }
    assert guarded == {"portable": True, "duckdb": False}
