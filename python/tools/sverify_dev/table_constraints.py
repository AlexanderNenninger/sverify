"""Delta and Iceberg tables with constraints, read as facts (`sverify.io`).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

A `DeltaSource` or `IcebergSource` hands the nodes reading it what the
table's metadata says of every row: NOT NULL columns and Iceberg `required`
fields (the schema), Delta CHECK constraints (`delta.constraints.*`) and
per-file statistics. A precondition that follows from them is discharged
without reading the data (`Discharged(source="Delta constraint")`). The
metadata is trusted: `sverify/io/delta.py` says the schema and the CHECK
constraints are enforced by writers.

This corpus builds small tables shaped after public datasets, from code, in
a temporary directory: NYC TLC yellow taxi trips
(https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf),
TPC-H `lineitem` and `orders` (the TPC-H specification's columns, no data
generator), and a card payments table. Each case runs a transform over the
table with `requires` and `ensures`, and records how each precondition was
established. It then runs the same transform over the rows the case wrote,
as a `StaticSource` (no metadata, so every precondition is checked on the
data), which says whether the data meets the preconditions. Some tables
break their own metadata: a commit that adds a CHECK constraint or a NOT
NULL column without checking the rows (a writer that skips the check,
written here as a log commit), a file whose statistics are wrong, and an
Iceberg column made `required` over a NULL with pyiceberg's
`allow_incompatible_changes`.

The outcome of a case:

* `proved`: the run passed, the data meets every precondition, and some
  were discharged from metadata;
* `checked on data`: the same, with every precondition checked on the data;
* `caught`: the run raised `PreconditionError`, and the data breaks a
  precondition;
* `wrong`: the run passed, but the data breaks a precondition that was
  discharged from metadata, so the output may break `ensures` with no error.
  Each carries the `bug` it is.

`expressions` records, for CHECK expressions a user may write, what delta-rs
stores and whether sverify reads the stored text.

`python -m sverify_dev.table_constraints` prints the totals; `--write`
rewrites the ledger `python/tests/table_constraints.json` and `--check` exits
1 if it is stale; `tests/test_table_constraints.py` compares a fresh run with
it.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import re
import tempfile
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa

from sverify_dev.generated import write_or_check

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "python" / "tests" / "table_constraints.json"

#: What the ledger says about where the trust in metadata is stated.
TRUST = {
    "delta.py": (
        "python/src/sverify/io/delta.py's module docstring: schema nullability and CHECK "
        "constraints are 'enforced by writers', statistics 'trusted'; internal, not in the "
        "API reference"
    ),
    "user docs": (
        "docs/how-to-table-formats.md, 'What a refresh trusts and proves', and "
        "docs/trusted-base.md's table-format metadata entry: the refresh trusts that the "
        "table's writers kept its metadata true (ruling 380)"
    ),
    "report": (
        "a refresh report marks a precondition proved from metadata 'trusted', as in "
        "'(Delta constraint, trusted)', and names a contradiction it found"
    ),
}

#: The bugs a wrong case pins, with the issue to file.
BUGS = {
    "consistent false statistics": (
        "statistics a writer rewrote so that no NULL count contradicts them discharge a "
        "precondition the rows break, and the output breaks `ensures` with no error. A "
        "default refresh trusts the table's writers (docs/trusted-base.md); "
        "`refresh(audit=True)` checks what the metadata proved and fails (ruling 380, T3)"
    ),
}


def _first_line(e: BaseException, path: Path | None = None) -> str:
    """The first line of `e`'s message, with `path` (a temporary directory)
    written `<path>` so the ledger stays the same from run to run."""
    text = str(e) if path is None else str(e).replace(str(path), "<path>")
    lines = text.strip().splitlines() or [type(e).__name__]
    return f"{type(e).__name__}: {lines[0]}"[:200]


# -- Writing around a table's metadata ----------------------------------------


def commit_metadata(path: Path, edit: Callable[[dict[str, Any]], None], operation: str) -> None:
    """Append a Delta commit whose metaData is the latest one edited by `edit`,
    as a writer that does not check the rows already there would."""
    log = path / "_delta_log"
    commits = sorted(log.glob("*.json"))
    meta: dict[str, Any] = {}
    protocol: dict[str, Any] = {}
    for c in commits:
        for line in c.read_text().splitlines():
            action = json.loads(line)
            meta = action.get("metaData", meta)
            protocol = action.get("protocol", protocol)
    edit(meta)
    protocol = {**protocol, "minWriterVersion": max(3, protocol["minWriterVersion"])}
    actions = [
        {"commitInfo": {"timestamp": 0, "operation": operation, "operationParameters": {}}},
        {"protocol": protocol},
        {"metaData": meta},
    ]
    text = "\n".join(json.dumps(a) for a in actions) + "\n"
    (log / f"{len(commits):020d}.json").write_text(text)


def add_check(name: str, sql: str) -> Callable[[dict[str, Any]], None]:
    def edit(meta: dict[str, Any]) -> None:
        meta["configuration"][f"delta.constraints.{name}"] = sql

    return edit


def not_null(column: str) -> Callable[[dict[str, Any]], None]:
    def edit(meta: dict[str, Any]) -> None:
        schema = json.loads(meta["schemaString"])
        for f in schema["fields"]:
            if f["name"] == column:
                f["nullable"] = False
        meta["schemaString"] = json.dumps(schema)

    return edit


def set_min(path: Path, column: str, value: Any) -> None:
    """Rewrite the first commit's statistics so `column`'s minimum is `value`."""
    first = path / "_delta_log" / f"{0:020d}.json"
    out = []
    for line in first.read_text().splitlines():
        action = json.loads(line)
        if "add" in action:
            stats = json.loads(action["add"]["stats"])
            stats["minValues"][column] = value
            action["add"]["stats"] = json.dumps(stats)
        out.append(json.dumps(action))
    first.write_text("\n".join(out) + "\n")


# -- The tables -----------------------------------------------------------------


def _at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(2024, 1, day, hour, minute)


#: NYC TLC yellow taxi trips: a subset of the data dictionary's columns.
TAXI = pa.schema(
    [
        pa.field("VendorID", pa.int32(), nullable=False),
        pa.field("tpep_pickup_datetime", pa.timestamp("us"), nullable=False),
        pa.field("tpep_dropoff_datetime", pa.timestamp("us"), nullable=False),
        pa.field("passenger_count", pa.int64()),
        pa.field("trip_distance", pa.float64()),
        pa.field("payment_type", pa.int64()),
        pa.field("fare_amount", pa.float64()),
        pa.field("tip_amount", pa.float64()),
        pa.field("total_amount", pa.float64()),
    ]
)
TAXI_ROWS = [
    (1, _at(1, 0, 5), _at(1, 0, 17), 1, 2.1, 1, 11.4, 2.5, 16.9),
    (2, _at(1, 0, 9), _at(1, 0, 31), 2, 5.3, 2, 24.0, 0.0, 28.5),
    (2, _at(1, 1, 2), _at(1, 1, 10), 1, 0.9, 1, 6.5, 1.0, 9.5),
    (1, _at(2, 7, 40), _at(2, 8, 15), 3, 11.2, 4, 45.1, 0.0, 50.6),
]
TAXI_CHECKS = {
    "dropoff_after_pickup": "tpep_dropoff_datetime >= tpep_pickup_datetime",
    "payment_type": "payment_type IN (1, 2, 3, 4, 5, 6)",
    "distance": "trip_distance >= 0",
    "tip": "tip_amount >= 0",
}

#: TPC-H lineitem: the specification's columns, keys and decimals.
LINEITEM = pa.schema(
    [
        pa.field("l_orderkey", pa.int64(), nullable=False),
        pa.field("l_linenumber", pa.int32(), nullable=False),
        pa.field("l_quantity", pa.decimal128(15, 2), nullable=False),
        pa.field("l_extendedprice", pa.decimal128(15, 2), nullable=False),
        pa.field("l_discount", pa.decimal128(15, 2), nullable=False),
        pa.field("l_returnflag", pa.string(), nullable=False),
        pa.field("l_shipdate", pa.date32(), nullable=False),
        pa.field("l_receiptdate", pa.date32(), nullable=False),
    ]
)
_D, _DAY = Decimal, dt.date
LINEITEM_ROWS = [
    (1, 1, _D("17.00"), _D("21168.23"), _D("0.04"), "N", _DAY(1996, 3, 13), _DAY(1996, 3, 22)),
    (1, 2, _D("36.00"), _D("45983.16"), _D("0.09"), "N", _DAY(1996, 4, 12), _DAY(1996, 4, 20)),
    (2, 1, _D("38.00"), _D("44694.46"), _D("0.00"), "N", _DAY(1997, 1, 28), _DAY(1997, 2, 1)),
    (3, 1, _D("45.00"), _D("54058.05"), _D("0.06"), "R", _DAY(1994, 2, 2), _DAY(1994, 2, 23)),
]
LINEITEM_CHECKS = {
    "linenumber": "l_linenumber BETWEEN 1 AND 7",
    "discount": "l_discount BETWEEN 0.00 AND 0.10",
    "returnflag": "l_returnflag IN ('A', 'N', 'R')",
    "ship_before_receipt": "l_shipdate <= l_receiptdate",
}

#: Card payments, in cents.
PAYMENTS = pa.schema(
    [
        pa.field("payment_id", pa.int64(), nullable=False),
        pa.field("amount_cents", pa.int64()),
        pa.field("refunded_cents", pa.int64(), nullable=False),
        pa.field("currency", pa.string(), nullable=False),
        pa.field("card_last4", pa.string()),
    ]
)
PAYMENTS_ROWS = [
    (1, 450, 0, "EUR", "4242"),
    (2, 2599, 2599, "USD", "0005"),
    (3, 1200, 200, "GBP", "1881"),
]
PAYMENTS_CHECKS = {
    "non_negative": "amount_cents >= 0",
    "refund_non_negative": "refunded_cents >= 0",
    "refund_le_amount": "refunded_cents <= amount_cents",
    "currency": "currency IN ('EUR', 'USD', 'GBP')",
}


def table_of(schema: pa.Schema, rows: list[tuple]) -> pa.Table:
    dicts = [dict(zip(schema.names, r, strict=True)) for r in rows]
    return pa.Table.from_pylist(dicts, schema=schema)


def nullable(schema: pa.Schema) -> pa.Schema:
    return pa.schema([f.with_nullable(True) for f in schema])


# -- The transforms --------------------------------------------------------------


def _transforms() -> dict[str, Any]:
    import ibis
    from ibis import _

    import sverify as sv

    @sv.transform(
        requires={
            "trips": [
                _.tpep_pickup_datetime.notnull(),
                _.tpep_dropoff_datetime >= _.tpep_pickup_datetime,
                _.trip_distance >= 0.0,
                _.payment_type.between(1, 6),
                _.passenger_count.notnull(),
                _.fare_amount >= 0.0,
                _.total_amount <= 1000.0,
            ]
        },
        ensures=[_.tpep_dropoff_datetime >= _.tpep_pickup_datetime, _.trip_distance >= 0.0],
    )
    def trip_minutes(trips: Any) -> Any:
        return trips.select(
            "VendorID", "tpep_pickup_datetime", "tpep_dropoff_datetime", "trip_distance"
        )

    @sv.transform(
        requires={"trips": [_.passenger_count.notnull(), _.fare_amount >= 0.0]},
        ensures=[_.passenger_count.notnull(), _.fare_amount >= 0.0],
    )
    def fares(trips: Any) -> Any:
        return trips.select("VendorID", "passenger_count", "fare_amount")

    @sv.transform(
        requires={
            "lineitem": [
                _.l_linenumber.between(1, 7),
                _.l_discount <= ibis.literal(Decimal("0.10"), "decimal(15, 2)"),
                _.l_returnflag.isin(["A", "N", "R"]),
                _.l_shipdate <= _.l_receiptdate,
                sv.unique("l_orderkey", "l_linenumber"),
            ]
        },
        ensures=[_.l_shipdate <= _.l_receiptdate],
    )
    def shipped(lineitem: Any) -> Any:
        return lineitem.select("l_orderkey", "l_linenumber", "l_shipdate", "l_receiptdate")

    @sv.transform(
        requires={
            "payments": [
                _.amount_cents >= 0,
                _.refunded_cents >= 0,
                _.refunded_cents <= _.amount_cents,
            ]
        },
        ensures=[_.net_cents >= 0, _.amount_cents >= 0],
    )
    def net(payments: Any) -> Any:
        return payments.select(
            "payment_id", "amount_cents", net_cents=payments.amount_cents - payments.refunded_cents
        )

    @sv.transform(
        requires={
            "orders": [
                _.o_orderkey.notnull(),
                _.o_custkey.notnull(),
                sv.unique("o_orderkey"),
                _.o_totalprice >= 0.0,
                _.o_orderdate >= dt.date(1992, 1, 1),
                _.o_comment.notnull(),
            ]
        },
        ensures=[_.o_custkey.notnull()],
    )
    def customer_orders(orders: Any) -> Any:
        return orders.select("o_orderkey", "o_custkey", "o_totalprice")

    return {f.name: f for f in (trip_minutes, fares, shipped, net, customer_orders)}


# -- Cases -----------------------------------------------------------------------


@dataclass
class Built:
    """A table a case wrote: its source, the rows it holds, and what else to
    record."""

    source: Any
    rows: pa.Table
    notes: dict[str, Any] = field(default_factory=dict)


def _delta(path: Path, schema: pa.Schema, rows: list[tuple], **kw: Any) -> pa.Table:
    from deltalake import write_deltalake

    data = table_of(schema, rows)
    write_deltalake(path, data, **kw)
    return data


def _constrained(path: Path, checks: dict[str, str]) -> dict[str, str]:
    """Add `checks` through delta-rs, and return what it stored."""
    from deltalake import DeltaTable

    for name, sql in checks.items():
        DeltaTable(path).alter.add_constraint({name: sql})
    config = DeltaTable(path).metadata().configuration
    return {name: config[f"delta.constraints.{name}"] for name in checks}


def _source(path: Path, name: str) -> Any:
    from sverify.io import DeltaSource

    return DeltaSource(str(path), name=name)


def taxi_trips(d: Path) -> Built:
    rows = _delta(d, TAXI, TAXI_ROWS)
    return Built(_source(d, "trips"), rows, {"stored": _constrained(d, TAXI_CHECKS)})


def taxi_trips_few_stats(d: Path) -> Built:
    """Statistics for the first three columns only, as wide tables often
    configure (`delta.dataSkippingNumIndexedCols`), and no CHECK constraints."""
    rows = _delta(d, TAXI, TAXI_ROWS, configuration={"delta.dataSkippingNumIndexedCols": "3"})
    return Built(_source(d, "trips"), rows)


def lineitem(d: Path) -> Built:
    rows = _delta(d, LINEITEM, LINEITEM_ROWS)
    return Built(_source(d, "lineitem"), rows, {"stored": _constrained(d, LINEITEM_CHECKS)})


def payments(d: Path) -> Built:
    rows = _delta(d, PAYMENTS, PAYMENTS_ROWS)
    return Built(_source(d, "payments"), rows, {"stored": _constrained(d, PAYMENTS_CHECKS)})


def payments_card_check(d: Path) -> Built:
    """The same, with one more CHECK that sverify cannot read."""
    rows = _delta(d, PAYMENTS, PAYMENTS_ROWS)
    checks = {**PAYMENTS_CHECKS, "card_last4": "regexp_like(card_last4, '^[0-9]{4}$')"}
    return Built(_source(d, "payments"), rows, {"stored": _constrained(d, checks)})


def payments_check_violated(d: Path) -> Built:
    """Rows with a negative and a NULL amount, then a commit that adds the
    payments' CHECK constraints without checking them."""
    bad = [(4, -700, 0, "EUR", None), (5, None, 0, "USD", None)]
    rows = _delta(d, PAYMENTS, [*PAYMENTS_ROWS, *bad])

    def add_checks(meta: dict[str, Any]) -> None:
        for name, sql in PAYMENTS_CHECKS.items():
            add_check(name, sql)(meta)

    commit_metadata(d, add_checks, "ADD CONSTRAINT")
    return Built(_source(d, "payments"), rows)


def taxi_not_null_violated(d: Path) -> Built:
    """A NULL passenger count, then a commit that makes the column NOT NULL."""
    trips = [*TAXI_ROWS, (2, _at(3, 9), _at(3, 9, 20), None, 3.0, 1, 14.0, 2.0, 18.3)]
    rows = _delta(d, TAXI, trips)
    commit_metadata(d, not_null("passenger_count"), "CHANGE COLUMN")
    return Built(_source(d, "trips"), rows)


def taxi_stats_violated(d: Path) -> Built:
    """A refund trip with a negative fare, and the file's minimum fare
    rewritten to 0."""
    refund = (2, _at(3, 9), _at(3, 9, 20), 1, 3.0, 4, -14.0, 0.0, -14.0)
    rows = _delta(d, TAXI, [*TAXI_ROWS, refund])
    set_min(d, "fare_amount", 0.0)
    return Built(_source(d, "trips"), rows)


#: TPC-H orders, with `o_orderkey` the identifier field.
def _iceberg_orders(d: Path, rows: list[tuple], custkey_required: bool) -> tuple[Any, pa.Table]:
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, LongType, NestedField, StringType

    d.mkdir()
    catalog = SqlCatalog("corpus", uri=f"sqlite:///{d}/catalog.db", warehouse=f"file://{d}")
    catalog.create_namespace("tpch")
    schema = Schema(
        NestedField(1, "o_orderkey", LongType(), required=True),
        NestedField(2, "o_custkey", LongType(), required=custkey_required),
        NestedField(3, "o_orderstatus", StringType(), required=True),
        NestedField(4, "o_totalprice", DoubleType(), required=True),
        NestedField(5, "o_orderdate", DateType(), required=True),
        NestedField(6, "o_comment", StringType(), required=False),
        identifier_field_ids=[1],
    )
    table = catalog.create_table("tpch.orders", schema=schema)
    arrow = pa.schema(
        [
            pa.field("o_orderkey", pa.int64(), nullable=False),
            pa.field("o_custkey", pa.int64(), nullable=not custkey_required),
            pa.field("o_orderstatus", pa.string(), nullable=False),
            pa.field("o_totalprice", pa.float64(), nullable=False),
            pa.field("o_orderdate", pa.date32(), nullable=False),
            pa.field("o_comment", pa.string()),
        ]
    )
    data = table_of(arrow, rows)
    table.append(data)
    return catalog, data


ORDERS_ROWS = [
    (1, 370, "O", 172799.49, dt.date(1996, 1, 2), "nstructions sleep furiously"),
    (2, 781, "O", 38426.09, dt.date(1996, 12, 1), "foxes. pending accounts"),
    (3, 1234, "F", 205654.30, dt.date(1993, 10, 14), "sly final accounts"),
]


def iceberg_orders(d: Path) -> Built:
    from sverify.io import IcebergSource

    catalog, rows = _iceberg_orders(d, ORDERS_ROWS, custkey_required=True)
    return Built(IcebergSource(catalog, "tpch.orders", name="orders"), rows)


def iceberg_orders_duplicate_key(d: Path) -> Built:
    """An identifier field holds a key twice: Iceberg does not enforce it."""
    from sverify.io import IcebergSource

    dup = [*ORDERS_ROWS, (3, 99, "O", 10.0, dt.date(1998, 1, 1), "a second order 3")]
    catalog, rows = _iceberg_orders(d, dup, custkey_required=True)
    return Built(IcebergSource(catalog, "tpch.orders", name="orders"), rows)


def iceberg_orders_required_violated(d: Path) -> Built:
    """A NULL customer key, then the column made `required` by pyiceberg's
    schema update with `allow_incompatible_changes`."""
    from sverify.io import IcebergSource

    nulls = [*ORDERS_ROWS, (4, None, "P", 9.5, dt.date(1995, 5, 5), "no customer")]
    catalog, rows = _iceberg_orders(d, nulls, custkey_required=False)
    table = catalog.load_table("tpch.orders")
    with table.update_schema(allow_incompatible_changes=True) as update:
        update.update_column("o_custkey", required=True)
    return Built(IcebergSource(catalog, "tpch.orders", name="orders"), rows)


@dataclass(frozen=True)
class Case:
    build: Callable[[Path], Built]
    transform: str
    format: str
    shape: str
    sink: bool = False
    """Also write the node to a `DeltaSink`, and record what it stored."""
    bug: str | None = None
    """The `BUGS` entry a wrong outcome pins."""


CASES: dict[str, Case] = {
    "delta/taxi_trips": Case(taxi_trips, "trip_minutes", "delta", "NYC TLC yellow trips"),
    "delta/taxi_trips_few_stats": Case(
        taxi_trips_few_stats, "trip_minutes", "delta", "NYC TLC yellow trips"
    ),
    "delta/tpch_lineitem": Case(lineitem, "shipped", "delta", "TPC-H lineitem"),
    "delta/payments": Case(payments, "net", "delta", "card payments"),
    "delta/payments_card_check": Case(payments_card_check, "net", "delta", "card payments"),
    "delta/payments_check_violated": Case(
        payments_check_violated,
        "net",
        "delta",
        "card payments",
        sink=True,
    ),
    "delta/taxi_not_null_violated": Case(
        taxi_not_null_violated, "fares", "delta", "NYC TLC yellow trips"
    ),
    "delta/taxi_stats_violated": Case(
        taxi_stats_violated,
        "fares",
        "delta",
        "NYC TLC yellow trips",
        bug="consistent false statistics",
    ),
    "iceberg/tpch_orders": Case(iceberg_orders, "customer_orders", "iceberg", "TPC-H orders"),
    "iceberg/tpch_orders_duplicate_key": Case(
        iceberg_orders_duplicate_key, "customer_orders", "iceberg", "TPC-H orders"
    ),
    "iceberg/tpch_orders_required_violated": Case(
        iceberg_orders_required_violated,
        "customer_orders",
        "iceberg",
        "TPC-H orders",
    ),
}


def _run(node: Any) -> dict[str, Any]:
    """How a node's first refresh established each precondition, or why it raised."""
    try:
        report = node.refresh(engine="duckdb")[node.name]
    except Exception as e:  # noqa: BLE001 - a refusal is part of the record
        return {"raised": _first_line(e)}
    return {"preconditions": {p.condition: p.source for p in report.preconditions}}


def _holds(transform: Any, name: str, rows: pa.Table) -> str:
    """Whether `rows` meet the transform's preconditions, every one checked on
    the data: `"yes"` or the first one they break."""
    from sverify.io import StaticSource

    node = transform(StaticSource(rows.cast(nullable(rows.schema)), version=1, name=name))
    found = _run(node)
    return "yes" if "preconditions" in found else found["raised"]


def _breaks_ensures(transform: Any, out: pa.Table) -> list[str]:
    """The postconditions the output's rows break, checked on the data."""
    import sverify as sv
    from sverify.conditions import label
    from sverify.io import StaticSource

    broken = []
    for cond in transform.ensures:

        @sv.transform(requires={"out": [cond]})
        def check(out: Any) -> Any:
            return out

        rows = StaticSource(out.cast(nullable(out.schema)), version=1, name="out")
        if "raised" in _run(check(rows)):
            broken.append(label(cond))
    return broken


def _sink(node: Any, d: Path) -> dict[str, Any]:
    """Write `node` to a Delta sink: the constraints it stored, and how many of
    the stored rows break them."""
    import duckdb
    from deltalake import DeltaTable

    from sverify.io import DeltaSink

    uri = d / "sink"
    try:
        node.write(DeltaSink(str(uri))).refresh(engine="duckdb")
    except Exception as e:  # noqa: BLE001 - a refusal is part of the record
        return {"raised": _first_line(e, uri)}
    sink = DeltaTable(uri)
    checks = {
        k.removeprefix("delta.constraints."): v
        for k, v in sink.metadata().configuration.items()
        if k.startswith("delta.constraints.")
    }
    stored = pa.table(sink.to_pyarrow_table())
    con = duckdb.connect()
    con.register("t", stored)
    broken = {
        name: con.execute(f"SELECT count(*) FROM t WHERE ({sql}) IS NOT TRUE").fetchall()[0][0]
        for name, sql in sorted(checks.items())
    }
    return {"constraints": dict(sorted(checks.items())), "rows breaking them": broken}


def _facts(source: Any) -> list[str]:
    """What the source's metadata says of every row of its latest version, as
    the native read hands it to the nodes (`snapshot()` reads through Arrow,
    which refuses some tables)."""
    snap = source._native()
    facts = snap.facts if snap is not None else source.snapshot().facts
    return sorted(f.contradiction or f"{f.condition} ({f.source})" for f in facts if f.rows is None)


def _arrow_read(source: Any) -> str:
    """What reading the snapshot through Arrow (`snapshot()`) does."""
    try:
        snap = source.snapshot()
    except Exception as e:  # noqa: BLE001
        return _first_line(e)
    return f"{snap.table.num_rows} row(s)"


def _audit(node: Any) -> str:
    """What `refresh(audit=True)` does."""
    try:
        node.refresh(audit=True)
    except Exception as e:  # noqa: BLE001
        return _first_line(e)
    return "passes"


def _outcome(run: dict[str, Any], holds: str) -> str:
    from sverify.conditions import ON_DATA

    if "raised" in run:
        return "caught" if "PreconditionError" in run["raised"] and holds != "yes" else "refused"
    if holds != "yes":
        return "wrong"
    sources = set(run["preconditions"].values())
    return "checked on data" if sources == {ON_DATA} else "proved"


def entry(key: str) -> dict[str, Any]:
    case = CASES[key]
    transform = _transforms()[case.transform]
    with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = Path(tmp)
        built = case.build(d / "table")
        node = built.source.pipe(transform)
        run = _run(node)
        holds = _holds(transform, built.source.name, built.rows)
        out: dict[str, Any] = {
            "format": case.format,
            "shaped after": case.shape,
            "transform": case.transform,
            **built.notes,
            "facts": _facts(built.source),
            **run,
            "data meets requires": holds,
            "outcome": _outcome(run, holds),
        }
        if out["outcome"] == "wrong":
            out["output breaks ensures"] = _breaks_ensures(transform, node.to_arrow())
            out["arrow read"] = _arrow_read(built.source)
            out["audit"] = _audit(built.source.pipe(transform))
            if case.sink:
                out["sink"] = _sink(built.source.pipe(transform), d)
        if case.bug is not None:
            out["bug"] = case.bug
    return out


# -- CHECK expressions -------------------------------------------------------------

#: CHECK expressions over the payments-like table below, as a user writes them.
EXPRESSIONS = {
    "comparison": "amount >= 0",
    "is_not_null": "amount IS NOT NULL",
    "in_list": "currency IN ('EUR', 'USD')",
    "like": "currency LIKE 'E%' OR currency LIKE 'U%'",
    "upper": "currency = upper(currency)",
    "modulo": "amount % 5 = 0",
    "abs": "abs(amount) < 1000",
    "coalesce": "coalesce(amount, 0) >= 0",
    "two_columns": "done >= ts",
    "decimal_between": "price BETWEEN 0.00 AND 100.00",
    "decimal_lower_bound": "price >= 1.50",
    "timestamp_literal": "ts >= '2020-01-01'",
    "now": "ts <= now()",
    "cast": "CAST(amount AS DOUBLE) >= 0.0",
    "regexp_like": "regexp_like(currency, '^[A-Z]{3}$')",
    "length": "length(currency) = 3",
    "case": "CASE WHEN amount > 100 THEN price IS NOT NULL ELSE TRUE END",
}
EXPRESSION_SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("amount", pa.int64()),
        pa.field("currency", pa.string()),
        pa.field("price", pa.decimal128(12, 2)),
        pa.field("ts", pa.timestamp("us")),
        pa.field("done", pa.timestamp("us")),
    ]
)
EXPRESSION_ROW = (1, 5, "EUR", Decimal("1.50"), dt.datetime(2024, 1, 1), dt.datetime(2024, 1, 2))


def _stored_constraint(d: Path, name: str, sql: str) -> dict[str, Any]:
    _delta(d, EXPRESSION_SCHEMA, [EXPRESSION_ROW])
    try:
        stored = _constrained(d, {name: sql})[name]
    except Exception as e:  # noqa: BLE001 - delta-rs's refusal is the record
        return {"delta-rs refuses": _first_line(e)}
    return {"stored": stored}


def read_reason(sql: str, schema: pa.Schema) -> str | None:
    """None if sverify reads `sql` as a fact about every row of a table of
    `schema`, else why not."""
    import ibis
    from ibis import _

    from sverify.contracts import verify

    try:
        verify(
            ibis.table(ibis.Schema.from_pyarrow(schema), name="t"),
            requires={"t": [sql]},
            ensures=[getattr(_, schema.names[0]).notnull()],
            counterexamples=0,
            on_inferred="off",
        )
    except Exception as e:  # noqa: BLE001 - the reason is the record
        # `condition "<sql>": <why>`, or the error's first line.
        text = " ".join(str(e).split())
        why = text.split('": ', 1)[1] if '": ' in text else _first_line(e)
        return why.split(" fix or drop them")[0]
    return None


def expression(name: str, sql: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out: dict[str, Any] = {"written": sql, **_stored_constraint(Path(tmp) / "t", name, sql)}
    if "stored" in out:
        reason = read_reason(out["stored"], EXPRESSION_SCHEMA)
        out["read"] = reason is None
        if reason is not None:
            out["reason"] = reason
            out["waits on"] = next((w for match, w in WAITS_ON if match in reason), None)
    return out


#: What each kind of unread CHECK waits on.
WAITS_ON: tuple[tuple[str, str], ...] = (
    (
        "arrow_cast",
        "reading DataFusion's arrow_cast(), which delta-rs writes for a cast or a "
        "timestamp literal in a stored constraint",
    ),
)


#: What a run shows only in part.
EXPRESSION_NOTES = {
    "decimal_between": (
        "delta-rs stores a decimal literal as its unscaled integer: 100.00 becomes "
        "'10000'::decimal(12, 2), which delta-rs and sverify both read as 10000.00; "
        "the constraint is 100 times weaker than written"
    ),
    "decimal_lower_bound": (
        "the same: 1.50 is stored as '150', so delta-rs refuses the row with 1.50 "
        "the constraint was written for"
    ),
    "now": "delta-rs folds now() into the time the constraint is added",
    "case": "delta-rs refuses a row the expression is TRUE on (not investigated)",
}


def _stable(name: str, e: dict[str, Any]) -> dict[str, Any]:
    """The entry without the time `now()` was folded into."""
    when = re.compile(r"'\d{4}-\d\d-\d\dT[\d:.]+'")
    out = {k: when.sub("<when added>", v) if isinstance(v, str) else v for k, v in e.items()}
    return {**out, **({"note": EXPRESSION_NOTES[name]} if name in EXPRESSION_NOTES else {})}


def null_under_check() -> dict[str, Any]:
    """How delta-rs and sverify read a CHECK on a NULL: delta-rs refuses a row
    on which the expression is NULL (as Spark's Delta writer does), and
    sverify reads the constraint as TRUE on every row, so it implies NOT NULL."""
    import ibis
    from deltalake import write_deltalake
    from ibis import _

    from sverify.contracts import verify

    with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d = Path(tmp) / "t"
        _delta(d, EXPRESSION_SCHEMA, [EXPRESSION_ROW])
        _constrained(d, {"comparison": EXPRESSIONS["comparison"]})
        null = (2, None, "EUR", None, None, None)
        try:
            write_deltalake(d, table_of(EXPRESSION_SCHEMA, [null]), mode="append")
            writer = "accepts the row"
        except Exception as e:  # noqa: BLE001
            writer = f"refuses the row: {_first_line(e)}"
    report = verify(
        ibis.table(ibis.Schema.from_pyarrow(EXPRESSION_SCHEMA), name="t"),
        requires={"t": [EXPRESSIONS["comparison"]]},
        ensures=[_.amount.notnull()],
        counterexamples=0,
        on_inferred="off",
    )
    return {
        "constraint": EXPRESSIONS["comparison"],
        "delta-rs, a NULL amount": writer,
        "sverify proves amount IS NOT NULL from it": report.ensures[0].proved,
    }


def ledger() -> dict[str, Any]:
    cases = {key: entry(key) for key in CASES}
    expressions = {name: _stable(name, expression(name, sql)) for name, sql in EXPRESSIONS.items()}
    counts: collections.Counter[str] = collections.Counter()
    for c in cases.values():
        counts[f"cases {c['outcome']}"] += 1
    for e in expressions.values():
        if "delta-rs refuses" in e:
            counts["expressions delta-rs refuses"] += 1
        else:
            counts["expressions read" if e["read"] else "expressions not read"] += 1
    return {
        "trust": TRUST,
        "bugs": BUGS,
        "summary": dict(sorted(counts.items())),
        "cases": cases,
        "expressions": expressions,
        "null under check": null_under_check(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="rewrite the ledger")
    mode.add_argument("--check", action="store_true", help="exit 1 if the ledger is stale")
    args = ap.parse_args(argv)
    fresh = ledger()
    print(json.dumps(fresh["summary"], indent=1))
    if args.write or args.check:
        return write_or_check(LEDGER, fresh, check=args.check, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
