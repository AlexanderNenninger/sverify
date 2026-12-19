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
