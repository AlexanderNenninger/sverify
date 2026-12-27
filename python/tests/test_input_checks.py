"""One data-check path for the preconditions on the inputs (#4641, slice 6;
ruling 482, D4, F5, theorem T8): `Report.check_inputs`, a transform's check of
its bound inputs (`discharge`) and the store's check of its sources give one
answer on the same rows, and an input the plan's conditions need is refused
before the run when the connection lacks it."""

from __future__ import annotations

import copy
import dataclasses
import json
import re

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify.conditions import Frozen, condition_key, freeze
from sverify.contracts import discharge
from sverify.errors import ConditionError, PreconditionError, UnsupportedError

T = ibis.table({"x": "int64"}, name="t")
U = ibis.table({"k": "int64"}, name="u")
S = ibis.table({"a": "int64", "b": "int64"}, name="s")


def test_a_condition_only_input_missing_from_the_connection_is_refused_before_the_run():
    """`u` is a `references()` target the transform takes and does not read:
    it has no conditions of its own, and `t`'s foreign key reads it. A
    connection without `u` is refused before the run, by name, not passed or
    crashed on."""

    @sv.transform(requires={"t": [sv.references("x", to=("u", "k"))]}, check_requires=False)
    def f(t: ibis.Table, u: ibis.Table) -> ibis.Table:
        return t.select("x")

    f(T, U)
    report = f.report
    assert report is not None
    con = sv.connect()
    con.put("t", pa.table({"x": [1, 2]}))
    for check in (lambda: report.check_inputs(con), lambda: report.run(con)):
        with pytest.raises(PreconditionError, match=r"no table u in the connection"):
            check()


@pytest.mark.parametrize("rows", [{"b": [-1, -2], "a": [1, 2]}, {"b": [1, 2], "a": [-1, 2]}])
def test_check_inputs_and_discharge_give_one_answer_on_a_reordered_table(rows):
    """The report was verified over `s(a, b)`, and `_[0]` is `a`. Stored as
    `(b, a)`, the same rows give the same answer whichever path checks them."""
    report = sv.verify(S.select("a", "b"), requires={"s": [_[0] >= 0]})
    con = sv.connect()
    con.put("s", pa.table(rows))

    def answer(check) -> str | None:
        try:
            check()
        except PreconditionError as e:
            return str(e).split(":")[0]
        return None

    by_report = answer(lambda: report.check_inputs(con))
    by_discharge = answer(
        lambda: discharge(con.table("s"), "s", report._conditions["s"], None, None, "row(s) of s")
    )
    assert by_report == by_discharge


@pytest.mark.parametrize(
    ("rows", "broken"),
    [({"b": [-1, -2], "a": [1, 2]}, None), ({"b": [1, 2], "a": [-1, 2]}, "1 row(s) of s")],
)
def test_a_report_read_back_checks_its_inputs_by_the_plans_it_checked(rows, broken):
    """A report read back with `from_substrait` checked a request of its own,
    and checks a row precondition by its plan there, found by position
    (ruling 482, amendment K, M1 and M3): `_[0]`, bound over `s(a, b)`, is
    `a` on a table stored as `(b, a)`."""
    report = sv.verify(S.select("a", "b"), requires={"s": [_[0] >= 0]})
    back = sv.Report.from_substrait(report.to_substrait())
    con = sv.connect()
    con.put("s", pa.table(rows))
    if broken is None:
        back.check_inputs(con)
    else:
        with pytest.raises(PreconditionError, match=re.escape(broken)):
            back.check_inputs(con)


def test_data_that_breaks_a_precondition_is_the_error_when_the_proof_is_unproved():
    """The bound inputs are checked after the proof, by the plans it read, and
    before an unproved proof raises: the data's error comes first, as before
    (ruling 482, amendment G, H2)."""

    @sv.transform(requires={"t": [_.x > 0]}, ensures=[_.x > 5])
    def f(t):
        return t.select("x")

    con = sv.connect()
    con.put("t", pa.table({"x": pa.array([-1, 2], pa.int64())}))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        f(con.table("t"))


def test_a_reordered_table_on_a_plain_ibis_backend_is_checked_by_name():
    """A table of a backend sverify does not run keeps that backend's check,
    a named premise (ruling 482, amendment F), and reads a positional
    condition in its bound form, by name (F1): `_[0]`, bound over `s(a, b)`,
    is `a` on a table stored as `s(b, a)`."""

    pytest.importorskip("duckdb")
    backend = ibis.duckdb.connect()
    backend.raw_sql("CREATE TABLE s AS SELECT * FROM (VALUES (5, -1), (6, 2)) AS v(b, a)")
    cond = freeze(_[0] >= 0, S.schema(), "s")
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of s violate"):
        discharge(backend.table("s"), "s", [cond], None, None, "row(s) of s")


@needs_repo
def test_only_a_links_check_reaches_discharge_without_the_checked_request():
    """Ruling 482, amendments I and P: the store's checks pass the checked
    request too since slice 6b; a link's check is the one call without it, a
    named premise until slice 7 (amendment G, H8). Every other call passes
    the request, so its row preconditions run as the checker read them."""
    import ast

    src = ROOT / "python" / "src" / "sverify"
    without: set[tuple[str, str]] = set()
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for call in ast.walk(fn):
                if not isinstance(call, ast.Call):
                    continue
                f = call.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                at = {"discharge": 8, "_check_on_data": 6}.get(name or "")
                given = len(call.args) >= (at or 0) or any(
                    k.arg == "contract" for k in call.keywords
                )
                if at is not None and not given:
                    without.add((path.name, fn.name))
    assert without == {("contracts.py", "_link")}


THREE = [_.x >= 0, _.x < 100, _.x != 7]
LABELS = ["(_.x >= 0)", "(_.x < 100)", "(_.x != 7)"]


@pytest.mark.parametrize("k", range(3))
def test_a_tables_check_names_the_precondition_its_rows_break(k):
    """The checker gives `t`'s three preconditions as one plan whose columns
    come in its own order, `indices` naming each (ruling 482, amendment L, N4).
    Rows that break only the k-th, k + 1 of them, are refused naming it and
    its count, by `check_inputs` and by a transform alike: a reader that went
    by column position would name another."""
    report = sv.verify(T.select("x"), requires={"t": THREE})
    (entry,) = report._input_checks or []
    assert sorted(entry["indices"]) == [0, 1, 2]
    rows = [[-1] * (k + 1) + [1], [100] * (k + 1) + [1], [7] * (k + 1) + [1]][k]
    con = sv.connect()
    con.put("t", pa.table({"x": rows}))
    broken = rf"{k + 1} row\(s\) of t violate {re.escape(LABELS[k])}"
    with pytest.raises(PreconditionError, match=broken):
        report.check_inputs(con)

    @sv.transform(requires={"t": THREE})
    def f(t: ibis.Table) -> ibis.Table:
        return t.select("x")

    with pytest.raises(PreconditionError, match=broken):
        f(con.table("t"))


def _with_checks(report: sv.Report, change) -> sv.Report:
    checks = copy.deepcopy(report._input_checks or [])
    change(checks)
    return dataclasses.replace(report, _input_checks=checks)


def _read_nothing(checks: list) -> None:
    text = json.dumps(checks[0]["plan"]).replace('"names": ["t"]', '"names": ["no_such_table"]')
    checks[0]["plan"] = json.loads(text)


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (lambda c: c.clear(), r"has 0 plan\(s\), not one: no answer"),
        (lambda c: c[0]["indices"].pop(), r"leaves out \[\d\]: no answer"),
        (lambda c: c[0]["indices"].__setitem__(0, 9), r"names \[9\], not a precondition of t"),
        (lambda c: c[0]["indices"].append(0), r"gave 3 column\(s\), not 4: no answer"),
        (_read_nothing, r"\(_\.x >= 0\) raised on t: the check plan of t raised"),
    ],
    ids=["no-plan", "index-left-out", "foreign-index", "column-count", "plan-raises"],
)
def test_a_tables_check_that_is_no_answer_refuses_before_the_run(change, refusal):
    """The reader checks the checker's answer before it trusts it (N3): a
    table with no plan, indices that leave out or add a precondition, and a
    result of another number of columns are no answer. A plan that raises
    refuses naming the table, and its `requires` plans run one by one only to
    say which precondition's plan raises (M5): here none does."""
    report = sv.verify(T.select("x"), requires={"t": THREE})
    con = sv.connect()
    con.put("t", pa.table({"x": [1, 2]}))
    report.check_inputs(con)
    with pytest.raises(PreconditionError, match=refusal):
        _with_checks(report, change).check_inputs(con)


def test_a_check_that_cannot_be_written_refuses_before_the_run():
    """The checker writes the plan as an engine runs it, or says why it can't (#5559)."""
    report = sv.verify(T.select("x"), requires={"t": THREE})
    con = sv.connect()
    con.put("t", pa.table({"x": [1, 2]}))
    unwritten = _with_checks(report, lambda c: c[0].update(refused="this decimal arithmetic"))
    with pytest.raises(UnsupportedError, match="can't be written: this decimal") as refused:
        unwritten.check_inputs(con)
    assert refused.value.hint


#: The types of a column beside `b` that the proof's table lacks, or has with another type.
BESIDE = [
    "struct<f: int32>",
    "json",
    "map<string, int32>",
    "binary",
    "timestamp",
    "uint32",
    "int32",
]


@pytest.mark.parametrize("beside", BESIDE)
@pytest.mark.parametrize("sql", [False, True], ids=["ibis", "sql"])
def test_a_condition_on_the_table_itself_is_read_whatever_columns_are_unread(beside, sql):
    """`t.b > 0` was refused where the proof's table differs from `t` (#6214)."""
    t = ibis.table({"r": beside, "a": "int32", "b": "int32"}, name="t")
    query = "SELECT a FROM t" if sql else t.select("a")
    tables = {"t": t} if sql else None
    report = sv.verify(query, tables=tables, requires={"t": [t.b > t.a]}, counterexamples=0)
    assert report.verdict == "proved", report


def test_a_condition_on_the_table_itself_is_checked_on_the_data():
    t = ibis.table({"at": "timestamp", "b": "int32"}, name="t")
    report = sv.verify(t.select("b"), requires={"t": [t.b > 0]}, counterexamples=0)
    con = sv.connect()
    rows = pa.table({"at": pa.nulls(1, pa.timestamp("us")), "b": pa.array([5], pa.int32())})
    con.put("t", rows)
    assert report.run(con).to_pylist() == [{"b": 5}]
    con.put("t", rows.set_column(1, "b", pa.array([-5], pa.int32())))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
        report.run(con)


def test_a_condition_on_a_connections_table_is_read():
    pytest.importorskip("ibis.backends.duckdb")
    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE t AS SELECT 5::INTEGER AS b")
    t = con.table("t")
    assert sv.verify(t.select("b"), requires={"t": [t.b > 0]}).verdict == "proved"


def test_a_condition_on_another_table_is_refused():
    t, u = (ibis.table({"b": "int32", "r": "struct<f: int32>"}, name=n) for n in "tu")
    other = ibis.table({"b": "int64"}, name="t")
    for b in (u.b, other.b):
        with pytest.raises(ConditionError, match="belong to another relation"):
            sv.verify(t.select("b"), requires={"t": [b > 0]})


def test_a_timestamp_of_a_connection_is_the_declared_one():
    """DuckDB's `TIMESTAMP` is Ibis's `timestamp(6)`, which a `timestamp` means."""
    pytest.importorskip("duckdb")
    declared = ibis.table({"at": "timestamp", "b": "int32"}, name="t")

    @sv.transform(requires={"t": [declared.b > 0]})
    def f(t: ibis.Table) -> ibis.Table:
        return t.select("b")

    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE t AS SELECT TIMESTAMP '2020-01-01' AS at, 5::INTEGER AS b")
    f(con.table("t"))
    con.raw_sql("UPDATE t SET b = -5")
    with pytest.raises(PreconditionError):
        f(con.table("t"))


@pytest.mark.parametrize("name", ["t", "orders"])
def test_a_postcondition_on_an_input_says_nothing_of_the_result(name):
    """The result has the input's columns, and an input may have any name."""
    t = ibis.table({"b": "int32"}, name=name)

    @sv.transform(requires={"t": [_.b.between(1, 5)]}, ensures=[t.b > 0])
    def f(t: ibis.Table) -> ibis.Table:
        return t.select(b=(t.b + 1).cast("int32"))

    with pytest.raises(ConditionError, match="belong to another relation"):
        f(t)


def test_a_condition_on_the_table_itself_keeps_its_identity():
    """A store tells the conditions that are new to it by what each states."""
    t = ibis.table({"b": "int32"}, name="t")
    frozen = freeze(t.b > 0, t.schema(), "t")
    assert isinstance(frozen, Frozen)
    assert condition_key(frozen) == condition_key(t.b > 0) != condition_key(t.b > 1)
