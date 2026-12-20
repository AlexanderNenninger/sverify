"""`to_sql(optimize=True)` takes its plan through the route it writes for
(#4641, slice 4; ruling 482, F4, finding N3): the checker's rewrite only where
that route runs it (`routes.runs_rewrite`), the plan as written elsewhere. The
rewrite inherits the postconditions by T5 (`verified_holds_refining`,
`verified_holds_runs_refining` in `Statements.lean`); a native or re-checked
route rests on a check of the plan as written, so it writes that plan."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import contracts, routes
from sverify.errors import UnsupportedError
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


def _route(monkeypatch, kind: routes.Taken) -> None:
    """Every route chosen is taken as `kind`."""
    real = routes.choose

    def choose(r: Any, engine: Any, *args: Any, **kw: Any) -> routes.Route:
        return dataclasses.replace(real(r, engine, *args, **kw), taken=kind)

    monkeypatch.setattr(routes, "choose", choose)


@pytest.mark.parametrize("kind", ["native", "recheck"])
def test_optimize_on_a_route_that_runs_the_plan_as_written_writes_it(
    report, monkeypatch, kind: routes.Taken
):
    """A native or re-checked route runs the plan as written (`RUNS_REWRITE`),
    so its SQL is that plan with no rewrite comment, as `run` would run it."""
    _route(monkeypatch, kind)
    written = report.to_sql("duckdb")
    assert report.to_sql("duckdb", optimize=True) == written
    assert report._run_gates["to_sql"] == "route"


def _refuse_the_rewrite(monkeypatch) -> None:
    """DuckDB's dialect, made to refuse the rewrite (no DISTINCT left) and
    nothing else."""
    cls = type(dialect_of("duckdb"))
    real = cls.refuse_plan

    def refuse_plan(self: Any, plan: dict) -> None:
        if '"aggregate"' not in json.dumps(plan):
            raise ValueError("the spy refuses the rewrite")
        real(self, plan)

    monkeypatch.setattr(cls, "refuse_plan", refuse_plan)


def test_a_writer_that_refuses_only_the_rewrite_refuses_it_where_it_is_the_candidate(
    report, monkeypatch
):
    """On the translated route the rewrite is the candidate, and the dialect's
    refusal of it stands (`test_dialect_refusal`); on a re-checked route the
    plan as written is, so the same writer writes it."""
    written = report.to_sql("duckdb")
    _refuse_the_rewrite(monkeypatch)
    with pytest.raises(UnsupportedError, match="the spy refuses the rewrite"):
        report.to_sql("duckdb", optimize=True)
    _route(monkeypatch, "recheck")
    assert report.to_sql("duckdb", optimize=True) == written


def test_optimize_on_the_translated_route_writes_the_rewrite(report):
    """The route that runs the rewrite writes it, with its comment."""
    sql = report.to_sql("duckdb", optimize=True)
    assert sql.startswith(HEAD) and "GROUP BY" not in sql
    assert "to_sql" not in report._run_gates
