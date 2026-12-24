"""Realistic incremental pipelines across restarts and upgrades.

Each shape is a job of nodes over two Delta tables with their Change Data
Feed (orders and customers), each stored node in a Delta sink of its own, run
on DuckDB and on Polars. The job refreshes through batches of inserts,
deletes and updates on both tables, then restarts as a deployment would:

- `restart`: the same release, so every node resumes from its sink;
- `engine`: the engine's library at another version, so a node resumes where
  its plan is determined (`IncrementalView._engine_change`); a node whose
  plan leaves a value open is refused before it runs (the median shape);
- `meaning`: then a release whose `MEANING_CHANGES` names one more change, so
  every node recomputes and names the change (`meaning`), and resumes on the
  next start (`meaning_then_restart`).

After every refresh each node's state and its sink equal its plan run from
scratch on the sources' current tables. `pipeline_corpus.json` is the ledger:
for each shape and engine, how each node is maintained (`modes`) and how
each node started after each restart. `SVERIFY_UPDATE_SNAPSHOTS=1` rewrites
it; run it so without xdist (`-p no:xdist`), as each case writes the file."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from _pipelines import ORDERS, arrow_table, orders_table, rows
from sverify import _plugins, incremental
from sverify.engines import run
from sverify.io import DeltaSink, DeltaSource
from sverify.routes import RouteError

pytest.importorskip("polars")

LEDGER = Path(__file__).with_name("pipeline_corpus.json")
CDF = {"delta.enableChangeDataFeed": "true"}
#: What a release that changes a plan's meaning adds to `MEANING_CHANGES`.
NEXT_CHANGE = "#corpus"
#: Where a refused shape's entry changes: the route refuses a plan that
#: leaves a value open, and D1 closes the open measures.
MOVES_WITH = "D1 (#3152) and the route's refusal of open values"
#: The engines' own runtime, before a test moves it.
_RUNTIME = _plugins.runtime

CUSTOMERS = pa.schema(
    [pa.field("customer", pa.string(), nullable=False), pa.field("region", pa.string())]
)
ORDER_KEYS = [
    _.id.notnull(),
    sv.unique("id"),
    _.amount.notnull(),
    _.amount >= 0,
    _.amount < 1_000_000,
]
CUSTOMER_KEYS = [_.customer.notnull(), sv.unique("customer")]
#: What a node over both tables requires.
BOTH = {"orders": ORDER_KEYS, "customers": CUSTOMER_KEYS}


# -- transforms -------------------------------------------------------------------


@sv.transform(requires={"orders": ORDER_KEYS}, ensures=[sv.unique("id"), _.amount > 0])
def paid(orders):
    return orders.filter(orders.amount > 0)


@sv.transform(requires={"paid": [sv.unique("id"), _.amount > 0]}, ensures=[sv.unique("customer")])
def per_customer(paid):
    g = paid.group_by("customer")
    return g.aggregate(orders=paid.id.count(), total=paid.amount.sum(), top=paid.amount.max())


@sv.transform(requires=BOTH, ensures=[sv.unique("id")])
def with_region(orders, customers):
    j = orders.left_join(customers, orders.customer == customers.customer)
    return j.select(orders.id, orders.amount, customers.region)


@sv.transform(requires={"with_region": [sv.unique("id")]}, ensures=[sv.unique("region")])
def per_region(with_region):
    g = with_region.group_by("region")
    return g.aggregate(orders=with_region.id.count(), total=with_region.amount.sum())


@sv.transform(requires=BOTH, ensures=[sv.unique("customer")])
def buyers(customers, orders):
    return customers.semi_join(orders, customers.customer == orders.customer)


@sv.transform(requires=BOTH, ensures=[sv.unique("customer")])
def dormant(customers, orders):
    return customers.anti_join(orders, customers.customer == orders.customer)


@sv.transform(requires={"buyers": [sv.unique("customer")]}, ensures=[sv.unique("region")])
def buyers_per_region(buyers):
    return buyers.group_by("region").aggregate(buyers=buyers.customer.count())


@sv.transform(requires={"orders": ORDER_KEYS})
def typical(orders):
    # A median: a measure whose value the reference leaves open, so the
    # transform promises nothing on it (ruling 377).
    return orders.group_by("customer").aggregate(typical=orders.amount.median())


# -- shapes -----------------------------------------------------------------------

Sources = dict[str, DeltaSource]
#: Writes a node to a Delta sink of its own, named for the node.
Store = Callable[[object, str], object]

#: Each shape builds its last node from the sources, storing the nodes it
#: chains through; the last node's sink is added by `_job`.
SHAPES: dict[str, Callable[[Sources, Store], object]] = {
    # Two stored nodes chained: a filter kept by delta rules, then a state
    # per group over the first node's sink.
    "paid_per_customer": lambda s, store: per_customer(store(paid(s["orders"]), "paid")),
    # The same transforms composed into one node.
    "paid_per_customer_fused": lambda s, store: per_customer(paid(s["orders"])),
    # A stored left join, then an aggregate over its NULL group.
    "left_join_per_region": lambda s, store: per_region(
        store(with_region(s["orders"], s["customers"]), "with_region")
    ),
    # A stored semi join, then an aggregate.
    "semi_join_per_region": lambda s, store: buyers_per_region(
        store(buyers(s["customers"], s["orders"]), "buyers")
    ),
    # An anti join, sunk on its own.
    "anti_join": lambda s, store: dormant(s["customers"], s["orders"]),
    # A median per customer: refused, as a rerun need not reproduce it.
    "median_per_customer": lambda s, store: typical(s["orders"]),
}


def _customers(rs):
    return arrow_table(CUSTOMERS, rs)


def _create(path: Path, schema: pa.Schema, table: pa.Table) -> None:
    DeltaTable.create(str(path), schema, configuration=CDF)
    write_deltalake(str(path), table, mode="append")


def _batches(lake: Path) -> list[Callable[[], object]]:
    """Inserts, deletes and updates on both sources, in the order a day of a
    shop's changes might arrive."""
    orders, customers = str(lake / "orders"), str(lake / "customers")
    return [
        lambda: write_deltalake(
            orders, orders_table([(5, "cy", 40), (6, "dee", 7), (7, "ann", 0)]), mode="append"
        ),
        lambda: write_deltalake(customers, _customers([("dee", "north")]), mode="append"),
        lambda: DeltaTable(orders).delete("customer = 'bo'"),
        lambda: DeltaTable(orders).update({"amount": "amount + 1"}, predicate="id < 4"),
        lambda: DeltaTable(customers).update({"region": "'west'"}, predicate="customer = 'cy'"),
    ]


def _lake(tmp_path: Path) -> Path:
    lake = tmp_path / "lake"
    _create(
        lake / "orders",
        ORDERS,
        orders_table([(1, "ann", 10), (2, "bo", 5), (3, "ann", 0), (4, "cy", 12)]),
    )
    _create(
        lake / "customers",
        CUSTOMERS,
        _customers([("ann", "north"), ("bo", "south"), ("cy", "south"), ("eve", None)]),
    )
    return lake


def _job(shape: str, lake: Path, engine: str):
    sources = {t: DeltaSource(str(lake / t)) for t in ("orders", "customers")}

    stored: list = []

    def store(node, name):
        stored.append(node.write(DeltaSink(str(lake / f"{name}_{engine}"))))
        return stored[-1]

    store(SHAPES[shape](sources, store), "out")
    return stored, sources


def _modes(stored: list, engine: str) -> dict[str, str | None]:
    return {s.node.removesuffix(f"_{engine}"): s.mode for n in stored for s in n.status().nodes}


def _sorted(table: pa.Table) -> list[tuple]:
    return sorted(
        (tuple(r.values()) for r in table.to_pylist()),
        key=lambda r: tuple((v is None, v) for v in r),
    )


def _check(stored: list, sources: Sources, lake: Path) -> None:
    """Each stored node's state and its sink equal its plan run from scratch
    on the sources, each node's input recomputed the same way."""
    con = sv.connect()
    for src in sources.values():
        con.put(src.name, src.snapshot().table)
    for node in stored:
        want = run(con, node.internal_plan)
        con.put(node.name, want)
        assert rows(node) == _sorted(want), node.name
        sink = DeltaTable(str(lake / node.name)).to_pyarrow_table()
        assert _sorted(sink.select(want.schema.names)) == _sorted(want), node.name


def _restart(shape, lake, engine) -> dict[str, str]:
    """Start the job again and refresh it: how each stored node started."""
    stored, sources = _job(shape, lake, engine)
    report = stored[-1].refresh(engine=engine)
    _check(stored, sources, lake)
    # The ledger names neither the temporary directory nor the engine's release.
    version = _RUNTIME(engine)["engine_version"]
    out = {}
    for node in stored:
        started = report[node.name].started
        assert started is not None, node.name
        text = started.replace(str(lake), "<lake>").replace(f" {version} ", " <version> ")
        out[node.name.removesuffix(f"_{engine}")] = text.replace(f"_{engine}@", "@")
    return out


def _run(shape: str, engine: str, lake: Path, monkeypatch) -> dict:
    stored, sources = _job(shape, lake, engine)
    try:
        stored[-1].refresh(engine=engine)
    except RouteError as e:
        # The node is not run: its reason, without the node's name and engine.
        return {"refused": str(e).split(": ", 2)[2].split(":")[0], "moves_with": MOVES_WITH}
    _check(stored, sources, lake)
    for step in _batches(lake):
        step()
        stored[-1].refresh(engine=engine)
        _check(stored, sources, lake)
    out: dict[str, Any] = {
        "modes": _modes(stored, engine),
        "restart": _restart(shape, lake, engine),
    }
    write_deltalake(str(lake / "orders"), orders_table([(8, "eve", 3)]), mode="append")

    def moved(e):
        return {**_RUNTIME(e), "engine_version": "999.0.0"}

    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", moved)
        out["engine"] = _restart(shape, lake, engine)
        # A release never goes back: the rest runs on the moved engine.
        m.setattr(incremental, "MEANING_CHANGES", (*incremental.MEANING_CHANGES, NEXT_CHANGE))
        out["meaning"] = _restart(shape, lake, engine)
        # The recompute is stored under the new release: the next start resumes.
        out["meaning_then_restart"] = _restart(shape, lake, engine)
    changed = f"computed: sverify changed what this plan computes ({NEXT_CHANGE})"
    for node, started in out["meaning"].items():
        assert started.startswith(changed), (node, started)
    for restart in ("restart", "meaning_then_restart"):
        for node, started in out[restart].items():
            assert started.startswith("resumed from"), (restart, node, started)
    return out


def _ledger() -> dict:
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else {}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_a_pipeline_survives_restarts_and_upgrades(shape, engine, tmp_path, monkeypatch, snapshot):
    """The ledger with this case's entry replaced is the ledger exactly when the
    entry is."""
    ledger = _ledger()
    ledger.setdefault(shape, {})[engine] = _run(shape, engine, _lake(tmp_path), monkeypatch)
    snapshot(LEDGER, json.dumps(ledger, indent=2, sort_keys=True) + "\n")


def test_the_ledger_has_every_shape_on_every_engine():
    assert {(s, e) for s, es in _ledger().items() for e in es} == {
        (s, e) for s in SHAPES for e in DUCKDB_POLARS
    }
