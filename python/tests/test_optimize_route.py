"""`to_sql(optimize=True)` takes its plan through the route it writes for
(#4641, slice 4; ruling 482, F4, finding N3): the checker's rewrite only where
that route runs it (`routes.runs_rewrite`), and the plan as written where the
dialect's writer refuses the rewrite. The rewrite inherits the postconditions
by T5 (`verified_holds_refining`, `verified_holds_runs_refining` in
`Statements.lean`); a native or re-checked route rests on a check of the plan
as written, so it writes that plan."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import contracts, routes
from sverify.sql import dialect_of

T = ibis.table({"id": "int64", "g": "int64", "a": "int64"}, name="t")
KEY = {"t": [sv.unique("id"), _.a >= 0, _.a <= 1000]}
HEAD = "-- sverify rewrote this query"


@pytest.fixture
def report(monkeypatch) -> sv.Report:
    """A report the checker rewrote: DISTINCT on a key, as a projection."""
    monkeypatch.setattr(contracts, "_RULES", ["DISTINCT on a key"])
    r = sv.verify(T.distinct(), requires=KEY)
    assert r._run_plan is not None
    return r


@pytest.mark.parametrize("kind", ["native", "recheck"])
def test_optimize_on_a_route_that_runs_the_plan_as_written_writes_it(report, monkeypatch, kind):
    """A native or re-checked route runs the plan as written (`RUNS_REWRITE`),
    so its SQL is that plan with no rewrite comment, as `run` would run it."""
    real = routes.choose

    def choose(r: Any, engine: Any, *args: Any, **kw: Any) -> routes.Route:
        return dataclasses.replace(real(r, engine, *args, **kw), taken=kind)

    monkeypatch.setattr(routes, "choose", choose)
    written = report.to_sql("duckdb")
    assert report.to_sql("duckdb", optimize=True) == written
    assert report._run_gates["to_sql"] == "route"


def test_optimize_where_the_writer_refuses_only_the_rewrite_writes_the_plan_as_written(
    report, monkeypatch
):
    """The rewrite is one candidate; where the dialect refuses it and not the
    plan as written, the SQL is the plan as written, without the comment that
    names the rewrite's preconditions, and the gate says why."""
    cls = type(dialect_of("duckdb"))
    real = cls.refuse_plan

    def refuse_plan(self: Any, plan: dict) -> None:
        if '"aggregate"' not in json.dumps(plan):  # the rewrite: no DISTINCT left
            raise ValueError("the spy refuses the rewrite")
        real(self, plan)

    written = report.to_sql("duckdb")
    monkeypatch.setattr(cls, "refuse_plan", refuse_plan)
    sql = report.to_sql("duckdb", optimize=True)
    assert sql == written and not sql.startswith(HEAD)
    assert report._run_gates["to_sql"] == "writer"


def test_optimize_on_the_translated_route_writes_the_rewrite(report):
    """The route that runs the rewrite writes it, with its comment."""
    sql = report.to_sql("duckdb", optimize=True)
    assert sql.startswith(HEAD) and "GROUP BY" not in sql
    assert "to_sql" not in report._run_gates
