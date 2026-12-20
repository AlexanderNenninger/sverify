"""One data-check path for the preconditions on the inputs (#4641, slice 6;
ruling 482, D4, F5, theorem T8): `Report.check_inputs`, a transform's check of
its bound inputs (`discharge`) and the store's check of its sources give one
answer on the same rows, and an input the plan's conditions need is refused
before the run when the connection lacks it."""

from __future__ import annotations

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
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
        lambda: discharge(
            con.table("s"), "s", report._conditions["s"], None, None, "row(s) of s"
        )
    )
    assert by_report == by_discharge
