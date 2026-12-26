"""The store's checks of its base tables by the checker's plans (#4641, slice
6b; ruling 482, amendment P): a view's registration and each batch run the
per-table plan of every checked request that states preconditions on the
table, and a quarantine split that `row_failures` proposes stands only where
those plans certify it."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import _quarantine
from sverify import report as report_module
from sverify.errors import PreconditionError
from sverify.incremental import Changes, Pipeline
from sverify.io import StaticSource

SCHEMA = pa.schema([("id", pa.int64()), ("amount", pa.int64())])
LOW, HIGH = "(_.amount >= 0)", "(_.amount < 100)"


def table(rows) -> pa.Table:
    return pa.Table.from_pylist([dict(zip(SCHEMA.names, r, strict=True)) for r in rows], SCHEMA)


def make(policy: Any = "quarantine") -> Any:
    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 100]},
        ensures=[_.amount >= 0],
        on_violation=policy,
    )
    def paid(orders):
        return orders.select("id", "amount")

    return paid


def bag(t: pa.Table) -> Counter:
    return Counter((r["id"], r["amount"]) for r in t.to_pylist())


def test_a_batch_the_plans_pass_runs_no_proposal(monkeypatch):
    """U6: where every request's plan is TRUE on every row, nothing proposes a
    split; a batch with a breaking row is split and certified."""
    calls: list[int] = []
    real = _quarantine.row_failures

    def spy(con, rows, conds):
        calls.append(rows.num_rows)
        return real(con, rows, conds)

    monkeypatch.setattr(_quarantine, "row_failures", spy)
    orders = StaticSource(table([(1, 30), (2, 7)]), name="orders")
    node = orders.pipe(make())
    node.refresh()
    assert calls == []
    orders.apply(Changes(inserts=table([(3, -5), (4, 8)])))
    r = node.refresh()
    assert calls and r[node.name].quarantined == 1
    assert bag(node.to_arrow()) == Counter({(1, 30): 1, (2, 7): 1, (4, 8): 1})


def _true_positions(rows: pa.Table, keep) -> pa.Array:
    return pa.array(
        [i for i, a in enumerate(rows.column("amount").to_pylist()) if keep(a)], pa.int64()
    )


PROPOSALS = {
    # A breaking row the proposal keeps: the kept rows fail the plans.
    "keeps-a-breaking-row": (lambda rows: [], r"1 kept row\(s\) break \(_\.amount >= 0\)"),
    # A row that breaks nothing, set aside: its group meets every precondition.
    "sets-aside-a-good-row": (
        lambda rows: [(LOW, _true_positions(rows, lambda a: True))],
        r"a row set aside meets every precondition",
    ),
    # The right rows, for the wrong precondition: the counts disagree (U7).
    "names-the-wrong-precondition": (
        lambda rows: [(HIGH, _true_positions(rows, lambda a: a < 0))],
        r"1 row\(s\) are set aside for \(_\.amount < 100\), and its check finds 0",
    ),
}


@pytest.mark.parametrize("case", list(PROPOSALS))
def test_a_split_the_plans_do_not_certify_is_refused(monkeypatch, case):
    """U5 and U7: the proposal is trusted for nothing. Kept rows that break a
    precondition, a row set aside that breaks none, or reasons whose counts
    the plans contradict refuse the split, naming the table; nothing is set
    aside on the proposal's word."""
    propose, refusal = PROPOSALS[case]
    monkeypatch.setattr(_quarantine, "row_failures", lambda con, rows, conds: propose(rows))
    orders = StaticSource(table([(1, 30), (2, -5)]), name="orders")
    node = orders.pipe(make())
    with pytest.raises(PreconditionError, match=refusal) as e:
        node.refresh()
    assert str(e.value).startswith("the split of orders's rows is no answer: ")


def test_each_view_checks_a_batch_by_its_own_request(monkeypatch):
    """U2: two views on `orders`, each from its own transform, check each
    batch by their own request's plan, and a breaking row is refused by name."""
    runs: list[str] = []
    real = report_module.table_holds

    def spy(con, contract, table, engine):
        runs.append(table)
        return real(con, contract, table, engine)

    monkeypatch.setattr(report_module, "table_holds", spy)
    con = sv.connect()
    con.put("orders", table([(1, 30)]))
    pipe = Pipeline(con)
    pipe.view("a", make("error")(con.table("orders")))

    @sv.transform(requires={"orders": [_.amount != 13]})
    def lucky(orders):
        return orders.select("id")

    pipe.view("b", lucky(con.table("orders")))
    assert [len(rs) for rs in pipe.checks.values()] == [2]
    runs.clear()
    pipe.apply({"orders": Changes(inserts=table([(2, 7)]))})
    assert runs == ["orders", "orders"]
    broken = r"1 inserted row\(s\) of orders violate \(_\.amount != 13\)"
    with pytest.raises(PreconditionError, match=broken):
        pipe.apply({"orders": Changes(inserts=table([(3, 13)]))})


class _Plans:
    """A `RowCheck` whose plans check `LOW` only, and pass where it holds."""

    def __init__(self) -> None:
        self.certified = 0

    def covers(self, label: str) -> bool:
        return label == LOW

    def clean(self, rows: pa.Table) -> bool:
        return all(a >= 0 for a in rows.column("amount").to_pylist())

    def certify(self, kept, aside, conditions) -> None:
        self.certified += 1


@pytest.mark.parametrize("bad", [(2, 500), (2, -5)], ids=["plans-pass", "plans-fail"])
def test_a_condition_no_plan_checks_is_split_as_proposed(bad):
    """A store condition no checked request states (`HIGH` here, Z2) is split
    on `row_failures`' word, as without the plans: where the plans pass, it is
    the only one proposed and nothing is certified; where they fail, its
    rows are set aside without a group to certify them in."""
    check = _Plans()
    rows = _quarantine.weighted(table([(1, 30), (3, 200), bad]), 1)
    out = _quarantine.split_rows(sv.connect(), rows, [_.amount >= 0, _.amount < 100], check)
    assert bag(_quarantine.rows_of(out.ok)) == Counter({(1, 30): 1})
    assert len(out.bad) == 2
    assert check.certified == (bad[1] < 0)


def test_the_overlay_reads_a_base_table_duckdb_holds():
    """X4: a base table held as a table DuckDB keeps (`Resident`) reaches the
    overlay connection a request's own name binds; the overlay reads it where
    it is, in the process's database."""
    pytest.importorskip("sverify_duckdb")
    from sverify._state import Merger
    from sverify_duckdb import DuckDBStore
    from sverify_duckdb.database import Resident

    con = sv.connect("duckdb")
    rows = table([(1, 30), (2, 7)])
    z = _quarantine.weighted(rows, 1)
    held = Merger(con, z.schema, DuckDBStore())(z, z.slice(0, 0), keep=True)
    assert isinstance(held, Resident)
    con.put("orders", held)
    pipe = Pipeline(con, "duckdb")
    with pipe._bound("orders", "o") as t:
        assert bag(t.select("id", "amount").to_pyarrow()) == bag(rows)


def test_a_stated_precondition_with_no_plan_refuses_the_split():
    """Z3: a precondition a checked request states with no plan (a declared
    text fact here) is one a proof rests on, so no split stands on the
    proposal for it; one no checked request states is split as proposed (Z2)."""
    from types import SimpleNamespace

    from sverify.incremental import _RowCheck

    request = {"labels": {"requires": [f"orders: {LOW}"], "text": {"orders": [f"orders: {HIGH}"]}}}
    check = _RowCheck(SimpleNamespace(checks={"orders": [("orders", request)]}), "orders")  # type: ignore[arg-type]
    assert check.covers(LOW)
    assert not check.covers("(_.id > 0)")
    rows = _quarantine.weighted(table([(1, 30)]), 1)
    no_plan = r"\(_\.amount < 100\), a precondition of orders, has no plan"
    with pytest.raises(PreconditionError, match=no_plan):
        _quarantine.split_rows(sv.connect(), rows, [_.amount < 100], check)
