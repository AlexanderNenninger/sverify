"""Nodes that hold the remainder of a decimal product, over sinks that `release/0.12` wrote
after #5682, so with a state per group. With that branch's sverify and deltalake,
`python nodes.py` writes `tables/` beside this file; tests/test_computed_decimals.py goes on
from them over a source that has forgotten a group."""

import shutil
import sys
import warnings
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from sverify.io import DeltaSink, from_query


def rows(ids: Any) -> pa.Table:
    """Row `i` is in group `i // 2`."""
    ids = list(ids)
    price = pa.array([Decimal("1.11") * (i + 1) for i in ids], pa.decimal128(9, 2))
    rate = pa.array([Decimal("1.23")] * len(ids), pa.decimal128(4, 2))
    return pa.table({"i": pa.array(ids, pa.int64()), "price": price, "rate": rate})


def left(t: Any) -> Any:
    return (t.price * t.rate) % 5


def measures(t: Any) -> Any:
    x = left(t)
    found = t.group_by(k=t.i // 2).agg(sum=x.sum(), min=x.min(), max=x.max(), mean=x.mean())
    return found.mutate(next=found.max + 1)


def key(t: Any) -> Any:
    return t.group_by(k=left(t)).agg(n=t.count())


def distinct(t: Any) -> Any:
    return t.select(k=left(t)).distinct()


def unused(t: Any) -> Any:
    return t.mutate(z=left(t)).group_by(k=t.i // 2).agg(sum=t.price.sum())


NODES = {f.__name__: f for f in (measures, key, distinct, unused)}


def node(name: str, root: Path, held: Any) -> Any:
    """`held` are the rows that the source returns."""
    table = rows(held)
    source = from_query(
        lambda since: table if since is None else table.filter(pc.field("i") > since),
        cursor_on="i",
        name="t",
    )
    return source.pipe(NODES[name]).write(DeltaSink(str(root / name)))


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / "tables"
    root = Path("/tmp/remainders")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    for name in NODES:
        done = node(name, root, range(4))
        done.refresh(engine="duckdb")
        assert done._stage.view.strategy == "state per group", name
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
