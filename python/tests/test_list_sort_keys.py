"""A sort on a key that holds a list (#3004) or is a struct (#3098). Polars
and Spark order a NULL element or field lowest (polars-list-order-2,
spark-list-order), the reference greatest (#209), so the route refuses the
key where the checker's `Kind.mayList` does (#5626). DuckDB orders as the
reference."""

from __future__ import annotations

import json
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify import routes
from sverify._lean_eval import inline_tables, lean_rows
from sverify.contracts import _own_verdict
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json

T = ibis.table({"x": "string", "k": "array<int64>"}, name="t")
ROWS = [("null-element", [None]), ("plain", [0])]

QUERIES = {
    "limit": T.order_by(T.k).limit(1).select("x"),
    "limit-desc": T.order_by(T.k.desc()).limit(1).select("x"),
    "first": T.aggregate(f=T.x.first(order_by=T.k)),
    "collect": T.aggregate(a=T.x.collect(order_by=T.k)),
    "rank": T.select("x", n=ibis.rank().over(ibis.window(order_by=T.k))),
    "row_number": T.select("x", n=ibis.row_number().over(ibis.window(order_by=T.k))),
}


def table() -> pa.Table:
    keys = pa.array([r[1] for r in ROWS], pa.list_(pa.int64()))
    return pa.table({"x": [r[0] for r in ROWS], "k": keys})


def write(report: Any, engine: str) -> None:
    """Write the plan for `engine`: Spark's SQL, or a run on Polars."""
    pytest.importorskip(f"sverify_{engine}")
    if engine == "spark":
        report.to_sql("spark")
        return
    con = sv.connect()
    con.put("t", table())
    report.run(con, engine)


@pytest.mark.parametrize("engine", ["polars", "spark"])
@pytest.mark.parametrize("name", list(QUERIES))
def test_a_sort_on_a_list_key_is_refused(name: str, engine: str) -> None:
    report = sv.verify(QUERIES[name], counterexamples=0)
    with pytest.raises(sv.errors.RouteError, match="#3004"):
        write(report, engine)


@pytest.mark.parametrize("name", list(QUERIES))
def test_duckdb_runs_it_as_the_reference(name: str) -> None:
    query = QUERIES[name]
    plan = json.loads(written_plan(to_substrait_json(query)))
    want = lean_rows(json.dumps(inline_tables(plan, {"t": ROWS})))
    con = sv.connect()
    con.put("t", table())
    got = sv.verify(query, counterexamples=0).run(con, "duckdb").to_pylist()
    assert sorted(map(repr, (tuple(r.values()) for r in got))) == sorted(map(repr, want))


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_scalar_key_beside_a_list_column_is_written(engine: str) -> None:
    """Only the key's kind counts, not the other columns'."""
    report = sv.verify(T.order_by(T.x).limit(1), counterexamples=0)
    write(report, engine)


def test_polars_refuses_a_struct_key_that_holds_a_list() -> None:
    pytest.importorskip("sverify_polars")
    t = ibis.table({"s": "struct<a: array<int64>>"}, name="t")
    report = sv.verify(t.order_by(t.s).limit(1), counterexamples=0)
    con = sv.connect()
    kind = pa.struct([("a", pa.list_(pa.int64()))])
    con.put("t", pa.table({"s": pa.array([{"a": [None]}, {"a": [0]}], kind)}))
    with pytest.raises(sv.errors.RouteError, match="#3004"):
        report.run(con, "polars")


#: A struct whose NULL field sorts it last under the reference, first on Polars.
S = ibis.table({"x": "string", "s": "struct<a: int64, b: int64>"}, name="t")
S_ROWS = [("nullfield", {"a": 1, "b": None}), ("plain", {"a": 1, "b": 2})]
STRUCT_QUERIES = {
    "limit": S.order_by(S.s).limit(1).select("x"),
    "first": S.aggregate(f=S.x.first(order_by=S.s)),
    "row_number": S.select("x", n=ibis.row_number().over(ibis.window(order_by=S.s))),
}


def struct_table() -> pa.Table:
    kind = pa.struct([("a", pa.int64()), ("b", pa.int64())])
    return pa.table({"x": [r[0] for r in S_ROWS], "s": pa.array([r[1] for r in S_ROWS], kind)})


@pytest.mark.parametrize("name", list(STRUCT_QUERIES))
def test_polars_refuses_a_struct_key(name: str) -> None:
    """Polars sorts `{a: 1, b: NULL}` before `{a: 1, b: 2}`: the limit would keep
    `nullfield`, where the reference keeps `plain`. The route refuses the key (#3098)."""
    pytest.importorskip("sverify_polars")
    report = sv.verify(STRUCT_QUERIES[name], counterexamples=0)
    con = sv.connect()
    con.put("t", struct_table())
    with pytest.raises(sv.errors.RouteError, match="#3098"):
        report.run(con, "polars")


@pytest.mark.parametrize("name", list(STRUCT_QUERIES))
def test_spark_writes_no_struct_key(name: str) -> None:
    """The route refuses the key (#3098) before the writer meets the struct column,
    which Spark's SQL doesn't have yet (#94). No Spark session."""
    pytest.importorskip("sverify_spark")
    report = sv.verify(STRUCT_QUERIES[name], counterexamples=0)
    with pytest.raises(sv.errors.RouteError, match="#3098"):
        report.to_sql("spark")


def test_the_reference_sorts_the_null_field_last() -> None:
    """The row the Polars writer would have kept is not the reference's."""
    plan = json.loads(written_plan(to_substrait_json(STRUCT_QUERIES["limit"])))
    assert lean_rows(json.dumps(inline_tables(plan, {"t": S_ROWS}))) == [("plain",)]


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_the_engines_semantics_does_not_prove_it(engine: str) -> None:
    """`semantics=engine` runs nothing, so the checker refuses the plan itself."""
    pytest.importorskip(f"sverify_{engine}")
    listed = sv.verify(QUERIES["limit"], semantics=engine, counterexamples=0).meaning
    assert listed is not None and listed.verdict == sv.Verdict.UNPROVED
    assert "list_null_order" in listed.open
    scalar = sv.verify(T.order_by(T.x).limit(1), semantics=engine, counterexamples=0).meaning
    assert scalar is not None and "list_null_order" not in scalar.open


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_the_engines_semantics_does_not_prove_a_comparison(engine: Any) -> None:
    """The report's verdict is the portable one, which stays proved; `meaning` is the engine's own,
    and names the option of two lists and not of two integers (#5628)."""
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(C.select(v=C.a < C.b), semantics=engine, counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED and not report._transfer
    assert report.meaning is not None and report.meaning.verdict == sv.Verdict.UNPROVED
    assert "list_null_order" in report.meaning.open
    scalar = sv.verify(C.select(v=C.i < C.j), semantics=engine, counterexamples=0).meaning
    assert scalar is not None and scalar.verdict == sv.Verdict.PROVED


def test_substrait_does_not_prove_it() -> None:
    """Substrait leaves the order of lists open, and nothing reads it at a sort."""
    report = sv.verify(QUERIES["limit"], semantics="substrait", counterexamples=0)
    assert report.verdict == sv.Verdict.UNPROVED
    assert any(f["option"] == "list_null_order" for f in report._transfer or ())


D = ibis.table({"x": "string", "d": "float64", "i": "int64"}, name="t")


@pytest.mark.parametrize(
    "query",
    [
        lambda k: D.order_by(k).limit(1).select("x"),
        lambda k: D.aggregate(f=D.x.first(order_by=k)),
        lambda k: D.select("x", n=ibis.rank().over(ibis.window(order_by=k))),
    ],
    ids=["order_by", "first", "rank"],
)
def test_a_double_key_names_how_it_sorts(query: Any) -> None:
    """A sort by a double depends on where NaN goes and whether the zeros tie, in every place a
    key stands; one by an integer doesn't (#5626). Substrait leaves NaN's place open."""

    def sorts(key: Any, semantics: str) -> set[str]:
        report = sv.verify(query(key), semantics=semantics, counterexamples=0)
        found = report._transfer if semantics == "substrait" else report._depends
        return {d["option"] for d in found or () if d["group"] == "rel.sort"} - {"null_order"}

    assert sorts(D.d, "portable") >= {"nan_order", "zero_sign"}
    assert sorts(D.d, "substrait") >= {"nan_order", "zero_sign"}
    for semantics in ("portable", "substrait"):
        assert not sorts(D.i, semantics) & {"nan_order", "zero_sign", "list_null_order"}


C = ibis.table({"a": "array<int64>", "b": "array<int64>", "i": "int64", "j": "int64"}, name="t")


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("plan", [*QUERIES.values(), C.select(v=C.a < C.b)],
                         ids=[*QUERIES, "lt"])  # fmt: skip
def test_no_basis_covers_how_a_list_is_ordered(plan: Any, engine: str) -> None:
    """No call of these plans takes a list (`Rel.listSite`), yet they order one, so the option's
    row stays among those the route rests on (#6467)."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    v = routes.verdict(sv.verify(plan, counterexamples=0), engine)
    assert v is not None
    assert "list_null_order" not in {o["option"] for o in v["unreached"]}, v


@pytest.mark.parametrize(
    "compare",
    [
        lambda a, b: a < b,
        lambda a, b: a <= b,
        lambda a, b: a > b,
        lambda a, b: a >= b,
        lambda a, b: a.between(b, b),
        ibis.greatest,
        ibis.least,
    ],
    ids=["lt", "le", "gt", "ge", "between", "greatest", "least"],
)
def test_a_comparison_of_lists_names_where_its_null_elements_go(compare: Any) -> None:
    """`[1, NULL] < [1, 3]` is NULL here, and no engine's own answer: of two lists the report names
    the option, of two integers it doesn't, and no other semantics proves it (#5628, ruling 575).
    Substrait's leaves the comparison of doubles open too, so it proves neither."""

    def reads(a: Any, b: Any, semantics: str) -> tuple[bool, sv.Verdict]:
        report = sv.verify(C.select(v=compare(a, b)), semantics=semantics, counterexamples=0)
        found = report._transfer if semantics == "substrait" else report._depends
        named = any(d["option"] == "list_null_order" for d in found or ())
        return named, report.verdict

    assert reads(C.a, C.b, "portable") == (True, sv.Verdict.PROVED)
    assert reads(C.a, C.b, "substrait") == (True, sv.Verdict.UNPROVED)
    assert reads(C.a, C.b, "duckdb") == (True, sv.Verdict.UNPROVED)
    for semantics in ("portable", "duckdb"):
        assert reads(C.i, C.j, semantics) == (False, sv.Verdict.PROVED)
    assert not reads(C.i, C.j, "substrait")[0]


def test_the_refusal_names_the_portable_semantics() -> None:
    """Ruling 575: under DuckDB's own semantics the report, and the run it refuses, say what to do
    instead. The run would give the NULL that DuckDB doesn't."""
    query = C.select(v=C.a < C.b)
    report = sv.verify(query, semantics="duckdb", counterexamples=0)
    con = sv.connect()
    lists = pa.list_(pa.int64())
    rows = {"a": pa.array([[1, None]], lists), "b": pa.array([[1, 3]], lists)}
    con.put("t", pa.table({**rows, "i": [0], "j": [0]}))
    with pytest.raises(sv.errors.RouteError, match=r"list_null_order.*semantics=\"portable\""):
        report.run(con, "duckdb")
    portable = sv.verify(query, counterexamples=0)
    assert portable.run(con, "duckdb").to_pylist() == [{"v": None}]
    assert report.meaning is not None
    line = report.meaning.line()
    assert "list_null_order" in line and 'semantics="portable"' in line
    assert "under the portable semantics: proved" in line


@pytest.mark.parametrize("name", ["limit", "rank"])
def test_a_sort_by_a_list_stays_proved_under_duckdb(name: str) -> None:
    """DuckDB sorts lists as the model does, so its own semantics proves the sort with no
    postcondition, though it doesn't prove a comparison of the same lists (ruling 575)."""
    report = sv.verify(QUERIES[name], semantics="duckdb", counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED and not report._transfer
    assert report.meaning is not None and not report.meaning.open


@pytest.mark.parametrize(
    "row", [("rel.sort", "list_null_order"), ("list.order", "list_null_order")], ids=["sort", "lt"]
)
def test_one_rule_unproves_an_open_order(row: tuple[str, str]) -> None:
    """A sort's key and a comparison reach "unproved" by one mark of the checker's, which the
    report doesn't show. An open option without the mark leaves the plan's verdict alone."""
    group, option = row
    opened = {"group": group, "option": option, "duckdb": ["LEAST"], "basis": None}

    def own(options: list[dict]) -> dict:
        meaning = {"profile": "duckdb", "raises": [], "raises_tested": [], "options": options}
        meaning |= {"ensures": [], "keys": []}
        return _own_verdict({"ensures": [], "keys": [], "meaning": meaning}, "duckdb")

    assert own([{**opened, "orders": True}])["transfer"] == {"ok": False, "failures": [opened]}
    assert "transfer" not in own([opened])


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
def test_ties_leave_a_sort_proved(semantics: Any) -> None:
    """The order among equal keys is open under a proved plan: it is no order of values that the
    profile leaves open (ruling 575)."""
    report = sv.verify(D.order_by(D.i).select("x"), semantics=semantics, counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED and not report._transfer
