"""A dialect's own refusals (`Dialect.refuse_plan`) hold on every path that
writes SQL, checked by the writer on the plan it writes (#4606)."""

from __future__ import annotations

import json

import ibis
import pytest

import sverify as sv
from sverify.engines.plan import to_sql
from sverify.nodes import Node
from sverify.sql import Unsupported, dialect_of

T = ibis.table({"x": "int64"}, name="t")


def _plan() -> str:
    plan = sv.verify(T.select("x")).internal_plan
    assert plan is not None
    return plan


def _refusing(name: str, refuses=lambda plan: True):
    """A DuckDB-like dialect named `name` that refuses the plans `refuses` picks."""

    class Refusing(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            if refuses(plan):
                raise ValueError("this writer refuses the plan")

    return Refusing(name)


def test_the_public_writer_refuses() -> None:
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        to_sql(_plan(), _refusing("acme"))


def test_a_node_without_a_report_refuses() -> None:
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        Node("t", T.select("x"), []).to_sql(_refusing("acme"))


def test_a_dialect_under_a_registered_engines_name_keeps_its_refusal() -> None:
    """The route check reads DuckDB's registered dialect; the writer reads
    the one passed."""
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        sv.verify(T.select("x")).to_sql(_refusing("duckdb"))


def test_the_optimized_plan_is_the_one_checked() -> None:
    """A dialect that refuses a plan without an aggregate takes the DISTINCT,
    and refuses the bare read the optimizer leaves where `x` is unique."""
    d = _refusing("duckdb", lambda plan: '"aggregate"' not in json.dumps(plan))
    report = sv.verify(T.distinct(), requires={"t": [sv.unique("x")]})
    assert "SELECT" in report.to_sql(d)
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        report.to_sql(d, optimize=True)


def test_a_refusal_without_a_message_still_refuses() -> None:
    class Silent(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            raise ValueError

    with pytest.raises(Unsupported, match="acme refuses the plan"):
        to_sql(_plan(), Silent("acme"))


_W = ibis.table(
    {"g": "int64", "s": "string", "p": "string", "d": "date", "x": "float64", "i": "int64"},
    name="t",
)


@pytest.mark.parametrize(
    "expr",
    [
        _W.select(m=_W.s.like(_W.p)),
        _W.group_by("g").aggregate(c=_W.d.collect()),
        _W.select(v=_W.x.var().over(ibis.window(order_by=_W.i, rows=(None, 0)))),
    ],
    ids=["like-a-column", "array-agg-of-dates", "var-over-a-growing-frame"],
)
def test_a_route_refuses_what_its_runner_cannot_translate(expr) -> None:
    """#4359, U41, U42, U44: Polars's route admitted these by their function
    names, and the run then refused them. The route asks the runner's own
    check (`Runtime.refuse_plan`, a translation that runs nothing)."""
    pytest.importorskip("sverify_polars")
    route = sv.verify(expr, on_inferred="ignore").route("polars")
    assert route.refused, route.why
