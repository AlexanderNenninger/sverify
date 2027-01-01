"""What `sverify.testing.assert_refresh` checks: small pipelines refreshed on an
engine through the changes that a store gets wrong most easily, each compared after
every change with its plan run from scratch on the same engine (#6903, ruling 688).
The pipelines are also those of sverify's own refresh tests, which draw the changes
at random (`sverify_dev.examples`).

Internal: not part of sverify's public API.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from inspect import signature
from typing import Any

import ibis
import ibis.expr.types as ir
import pyarrow as pa

from sverify._store import holds_tables, running_on, store_for
from sverify._weighted import arrow_of, expanded
from sverify.engine import connect, run_plan
from sverify.incremental import (
    Changes,
    IncrementalView,
    Pipeline,
    Row,
    StaticSource,
    Stored,
    arrow_rows,
    row_key,
)

type Rows = Sequence[tuple[Any, ...]]

SCHEMAS = {
    "orders": pa.schema([("id", pa.int64()), ("customer", pa.string()), ("amount", pa.int64())]),
    "customers": pa.schema([("name", pa.string()), ("city", pa.string())]),
    "readings": pa.schema([("key", pa.float64()), ("value", pa.int64())]),
}


def filter_project(orders: ir.Table) -> ir.Table:
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)


def inner_join(orders: ir.Table, customers: ir.Table) -> ir.Table:
    joined = orders.join(customers, orders.customer == customers.name)
    return joined.select(orders.id, customers.city)


def union_all(orders: ir.Table) -> ir.Table:
    few = orders.filter(orders.amount < 3)
    return ibis.union(orders.select("id"), few.select("id"), distinct=False)


def cross_filter(orders: ir.Table, customers: ir.Table) -> ir.Table:
    joined = orders.filter(orders.amount > 20).cross_join(customers)
    return joined.select(orders.id, customers.city)


def self_join(orders: ir.Table) -> ir.Table:
    other = orders.view()
    joined = orders.join(other, orders.customer == other.customer)
    return joined.select(id=orders.id, other=other.id)


def filter_join_compute(orders: ir.Table, customers: ir.Table) -> ir.Table:
    joined = orders.filter(orders.amount > 5).join(customers, orders.customer == customers.name)
    return joined.select(orders.id, customers.city, total=orders.amount + 1)


def totals(orders: ir.Table) -> ir.Table:
    return orders.group_by("customer").aggregate(n=orders.count(), total=orders.amount.sum())


def distinct_customers(orders: ir.Table) -> ir.Table:
    return orders.select("customer").distinct()


def left_join(orders: ir.Table, customers: ir.Table) -> ir.Table:
    joined = orders.left_join(customers, orders.customer == customers.name)
    return joined.select(orders.id, customers.city)


def highest(orders: ir.Table) -> ir.Table:
    return orders.group_by("customer").aggregate(top=orders.amount.max())


def double_rows(readings: ir.Table) -> ir.Table:
    return readings.filter(readings.value > 0)


def double_keys(readings: ir.Table) -> ir.Table:
    return readings.group_by("key").aggregate(n=readings.count(), total=readings.value.sum())


#: The pipelines, by name. The arguments of each are the tables it reads.
PIPELINES: dict[str, Callable[..., ir.Table]] = {
    f.__name__: f
    for f in (
        filter_project,
        inner_join,
        union_all,
        cross_filter,
        self_join,
        filter_join_compute,
        totals,
        distinct_customers,
        left_join,
        highest,
        double_rows,
        double_keys,
    )
}

NAN = float("nan")

#: Among the rows are some that an engine can take for one another: texts that differ in
#: case, the empty text and NULL, and integers that are one number as doubles (`BIG`).
BIG = 2**53

START: dict[str, Rows] = {
    "orders": [
        (1, "ada", 30),
        (1, "ada", 30),
        (2, "bob", 5),
        (3, None, 12),
        (4, "cy", None),
        (9, "bob", 21),
        (10, "", BIG),
        (11, "Ada", 30),
    ],
    "customers": [
        ("ada", "Paris"),
        ("bob", None),
        (None, "Rome"),
        ("cy", "Rome"),
        ("", "Oslo"),
        ("Ada", "Lima"),
    ],
    "readings": [(0.0, 1), (NAN, 2), (None, 3), (1.5, 4), (1.5, 4)],
}

FIRST = "the first refresh"
#: The step before which the pipeline is closed, and opened again on its stored rows.
RESTARTED = "a row with a NULL updated after a restart"

#: The refreshes one after another, each after the changes named: by table, the rows
#: added and the rows deleted.
STEPS: dict[str, dict[str, tuple[Rows, Rows]]] = {
    FIRST: {},
    "rows added": {
        "orders": ([(5, "ada", 25), (6, "dee", 40), (10, None, BIG + 1), (11, "ada", 30)], []),
        "readings": ([(-0.0, 5), (-NAN, 6), (None, 7)], []),
    },
    "rows deleted": {
        "orders": ([], [(2, "bob", 5), (6, "dee", 40), (10, "", BIG), (11, "Ada", 30)]),
        "readings": ([], [(0.0, 5), (NAN, 2)]),
    },
    "one of two equal rows deleted": {
        "orders": ([], [(1, "ada", 30)]),
        "readings": ([], [(1.5, 4)]),
    },
    "an old row updated": {
        "orders": ([(9, "bob", 22)], [(9, "bob", 21)]),
        "readings": ([(-0.0, 8)], [(-0.0, 1)]),
    },
    "a row moved to another key": {
        "orders": ([(5, "cy", 25)], [(5, "ada", 25)]),
        "readings": ([(1.5, 7)], [(None, 7)]),
    },
    RESTARTED: {
        "orders": ([(3, None, 50)], [(3, None, 12)]),
        "readings": ([(None, 9)], [(None, 3)]),
    },
    "both tables changed": {
        "orders": ([(8, "ada", 60)], [(4, "cy", None)]),
        "customers": ([("ada", "Oslo")], [("ada", "Paris")]),
    },
    "a deleted row added again": {
        "orders": ([(2, "bob", 5)], []),
        "customers": ([("ada", "Paris")], []),
        "readings": ([(NAN, 2)], []),
    },
    "every row deleted": {
        "orders": (
            [],
            [
                (1, "ada", 30),
                (2, "bob", 5),
                (3, None, 50),
                (5, "cy", 25),
                (8, "ada", 60),
                (9, "bob", 22),
                (10, None, BIG + 1),
                (11, "ada", 30),
            ],
        ),
        "readings": ([], [(NAN, 2), (NAN, 6), (-0.0, 8), (1.5, 4), (1.5, 7), (None, 9)]),
    },
    "rows added to none": {
        "orders": ([(1, "ada", 30)], []),
        "readings": ([(0.0, 1)], []),
    },
}


def _table(name: str, rows: Rows) -> pa.Table:
    schema = SCHEMAS[name]
    columns = {c: [r[i] for r in rows] for i, c in enumerate(schema.names)}
    return pa.table(columns, schema=schema)


def unequal(got: Sequence[Row], want: Sequence[Row]) -> tuple[dict[Row, int], dict[Row, int]]:
    """The rows that a refreshed view (`got`) lacks and those it has too many, against its
    plan run from scratch (`want`). Rows are equal as the model compares them (`row_key`)."""
    has, should = Counter(map(row_key, got)), Counter(map(row_key, want))
    return dict(should - has), dict(has - should)


def _from_scratch(view: IncrementalView, sources: Mapping[str, StaticSource]) -> list[Row]:
    """The rows of the view's plan over what the sources hold now, not over the store's copy
    of them, which a wrong store may have got wrong too."""
    con = connect(holds_tables(view.engine))
    for t, source in sources.items():
        con.put(t, source.snapshot().table)
    return arrow_rows(run_plan(con, view.plan, view.engine))


def _pipeline(
    engine: Any, name: str, sources: Mapping[str, StaticSource], stored: Stored | None = None
) -> tuple[Pipeline, IncrementalView]:
    """What a node's first refresh makes, without a proof or a route: an engine whose plugin
    has no manifest can be tested too."""
    pipe = Pipeline(connect(holds_tables(engine)), engine)
    tables = [pipe.source(t, source) for t, source in sources.items()]
    view = pipe.view(name, PIPELINES[name](*tables), resume=stored)
    pipe.seal()
    return pipe, view


def _stored(view: IncrementalView) -> Stored:
    """What a sink holds of `view` after a refresh."""
    return Stored(
        "the sink",
        "the sink",
        view.digest,
        view.pipeline.lineage(view.name),
        view.pipeline.digests(view.name),
        expanded(arrow_of(view.state)),
        semantics=view.semantics,
        conditions={},
    )


def _refreshed(engine: Any, name: str) -> Iterator[str]:
    """A line for the first step after which the pipeline `name` fails or differs from its
    plan run from scratch: a wrong state stays wrong, so later steps say nothing more."""
    sources = {
        t: StaticSource(_table(t, START[t]), name=t) for t in signature(PIPELINES[name]).parameters
    }
    step = FIRST
    try:
        with running_on(engine):
            pipe, view = _pipeline(engine, name, sources)
            for step, changed in STEPS.items():
                if step == RESTARTED:
                    pipe, view = _pipeline(engine, name, sources, _stored(view))
                    if not str(view.resumed).startswith("resumed from"):
                        yield f"  {name} ({step}): it did not resume: {view.resumed}"
                        return
                for t in changed.keys() & sources.keys():
                    added, deleted = changed[t]
                    sources[t].apply(Changes(_table(t, added), _table(t, deleted)))
                pipe.refresh()
                lacks, extra = unequal(view.rows(), _from_scratch(view, sources))
                if lacks or extra:
                    yield (f"  {name} ({step}): the refresh lacks {lacks} and has {extra} too many")
                    return
    except Exception as e:  # noqa: BLE001 - reported with the other pipelines
        yield f"  {name} ({step}) failed: {type(e).__name__}: {e}"


def problems(engine: Any) -> list[str]:
    """One line for each pipeline that goes wrong on `engine`, naming the step."""
    with running_on(engine):  # one that is missing or keeps no state raises its own error
        store_for(engine)
    return [p for name in PIPELINES for p in _refreshed(engine, name)]
