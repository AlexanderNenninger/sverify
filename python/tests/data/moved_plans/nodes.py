"""Nodes whose written plan a later release changed, though no value they stored was
wrong (#5908): arithmetic over values of two decimal types, or of a decimal and an
integer, which have one type since #5685. `python -I nodes.py` with sverify 0.12.1
from PyPI and deltalake writes `tables-0.12.1/` beside this file, and
tests/test_moved_plans.py goes on from it."""

import shutil
import sys
import warnings
from collections.abc import Callable, Iterable
from decimal import Decimal
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
from ibis import _

import sverify as sv
from sverify.io import DeltaSink, from_query

RELEASE = "0.12.1"
STORED = range(1, 6)
SCHEMA = pa.schema(
    [
        ("k", pa.int64()),
        ("e", pa.decimal128(4, 2)),
        ("d", pa.decimal128(9, 2)),
        ("n", pa.int8()),
    ]
)


def row(k: int) -> tuple[int, Decimal, Decimal, int]:
    return k, Decimal(f"{k}.25"), Decimal(f"{10 - 2 * k}.50"), k


def greatest(t: Any) -> Any:
    return ibis.greatest(t.e, t.d)


def greatest_int(t: Any) -> Any:
    return ibis.greatest(t.e, t.n)


def least(t: Any) -> Any:
    return ibis.least(t.e, t.d)


def union_product(t: Any) -> Any:
    """In SQL: Ibis takes no union of two types."""
    both = "SELECT k, e AS x FROM t WHERE k <= 3 UNION ALL SELECT k, d AS x FROM t WHERE k > 3"
    return sv.sql(f"SELECT k, x * x AS v FROM ({both}) u", tables={"t": t})


COLUMNS: dict[str, Callable[[Any], Any]] = {
    "greatest_product": lambda t: greatest(t) * greatest(t),
    "greatest_sum": lambda t: greatest(t) + greatest(t),
    "least_product": lambda t: least(t) * least(t),
    "greatestint_product": lambda t: greatest_int(t) * greatest_int(t),
    "greatestint_sum": lambda t: greatest_int(t) + greatest_int(t),
}
SHAPES = (*COLUMNS, "union_product")
BOUNDS = [_.e.between(0, 20), _.d.between(-20, 20), _.n.between(0, 20)]


def node(shape: str, root: Path, held: Iterable[int] = STORED) -> Any:
    """`held` are the keys of the rows that the source still returns."""

    def read(since: int | None) -> pa.Table:
        rows = [row(k) for k in held if since is None or k > since]
        return pa.Table.from_pylist([dict(zip(SCHEMA.names, r, strict=True)) for r in rows], SCHEMA)

    def query(t: Any) -> Any:
        return union_product(t) if shape not in COLUMNS else t.select("k", v=COLUMNS[shape](t))

    made = sv.transform(requires={"t": BOUNDS})(query)
    return from_query(read, cursor_on="k", name="t").pipe(made).write(DeltaSink(str(root / shape)))


if __name__ == "__main__":
    from importlib.metadata import version

    assert version("sverify") == RELEASE, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{RELEASE}"
    root = Path(f"/tmp/moved-{RELEASE}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    for shape in SHAPES:
        node(shape, root).refresh(engine="duckdb")
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
