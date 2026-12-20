"""One data-check path for the preconditions on the inputs (#4641, slice 6;
ruling 482, D4, F5, theorem T8): `Report.check_inputs`, a transform's check of
its bound inputs (`discharge`) and the store's check of its sources give one
answer on the same rows, and an input the plan's conditions need is refused
before the run when the connection lacks it."""

from __future__ import annotations

import re

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify.contracts import discharge
from sverify.errors import PreconditionError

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
    from sverify.conditions import freeze

    pytest.importorskip("duckdb")
    backend = ibis.duckdb.connect()
    backend.raw_sql("CREATE TABLE s AS SELECT * FROM (VALUES (5, -1), (6, 2)) AS v(b, a)")
    cond = freeze(_[0] >= 0, S.schema(), "s")
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of s violate"):
        discharge(backend.table("s"), "s", [cond], None, None, "row(s) of s")


@needs_repo
def test_only_the_store_and_a_links_check_reach_discharge_without_the_checked_request():
    """Ruling 482, amendment I (K3): until slice 6b, the store's source checks
    call `discharge` without the checked request, as main did; and a link's
    check, a named premise until slice 7 (amendment G, H8). Every other call
    passes the request, so its row preconditions run as the checker read them."""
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
                given = len(call.args) + len(call.keywords)
                if (name == "discharge" and given < 8) or (name == "_check_on_data" and given < 6):
                    without.add((path.name, fn.name))
    assert without == {
        ("incremental.py", "_check_requires"),  # 6b: registration
        ("incremental.py", "_check_batch"),  # 6b: a batch's `t$inserts`
        ("contracts.py", "_link"),  # slice 7: a link's check
    }
