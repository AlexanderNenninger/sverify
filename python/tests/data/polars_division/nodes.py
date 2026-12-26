"""Sinks with a quotient by one value that sverify 0.12.1 from PyPI wrote on Polars, which
multiplied by the divisor's reciprocal (#5996), and on DuckDB, which didn't.
`POLARS_MAX_THREADS=1 python -I nodes.py` with that release, Polars 2.2.0 and deltalake writes
`tables-0.12.1/` beside this file; tests/test_polars_division.py goes on from them. On one thread
the ten rows are one morsel; a row computed alone was divided exactly."""

import shutil
import sys
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource, from_query

#: `x / 49.0` is `i` exactly, and `x * (1 / 49.0)` isn't for any of these.
IDS = (1, 2, 3, 4, 6, 7, 8, 12, 13, 14)


def rows(ids: Any, plus: float = 0.0) -> pa.Table:
    ids = list(ids)
    return pa.table({"i": pa.array(ids, pa.int64()), "x": pa.array([i * 49.0 + plus for i in ids])})


def one() -> pa.Table:
    """49 rows of a single partition."""
    return pa.table({"i": pa.array(range(1, 50), pa.int64()), "g": pa.array([7] * 49, pa.int64())})


@sv.transform()
def quotient(t: Any) -> Any:
    return t.select("i", q=t.x / 49.0)


@sv.transform()
def share(t: Any) -> Any:
    """Every row but the last, whose share is 1.0: 49 / 49."""
    of = ibis.cume_dist().over(group_by="g", order_by="i")
    return t.mutate(q=of).filter(ibis._.q < 1.0).select("i", "q")


@sv.transform(requires={"t": [ibis._.x / 49.0 >= 6.5]}, on_violation="quarantine")
def aside(t: Any) -> Any:
    """The rows from 7 on, by a condition that divides."""
    return t.select("i", "x")


@sv.transform()
def plain(t: Any) -> Any:
    return t.select("i", "x")


def query(held: Any) -> Any:
    return from_query(
        lambda since: rows(i for i in held if since is None or i > since), cursor_on="i", name="t"
    )


def node(name: str, root: Path, held: Any = IDS, stored_on: str = "polars") -> Any:
    """`forgets` reads a query that returns the rows `held`, the others a Delta table. The sink is
    the one that the engine `stored_on` began."""
    table = "one" if name == "share" else "in"
    source = query(held) if name == "forgets" else DeltaSource(str(root / table), name="t")
    made = {"plain": plain, "share": share, "aside": aside}.get(name, quotient)
    return source.pipe(made).write(DeltaSink(str(root / place(name, stored_on))))


def place(name: str, stored_on: str) -> str:
    return name if stored_on == "polars" else f"{name}-{stored_on}"


#: The nodes stored, by the engine that stored them.
NAMES = {
    "polars": ("quotient", "forgets", "plain", "share", "aside"),
    "duckdb": ("quotient", "forgets", "share", "aside"),
}

if __name__ == "__main__":
    from importlib.metadata import version

    assert version("sverify") == "0.12.1", version("sverify")
    tables = Path(__file__).parent / "tables-0.12.1"
    root = Path("/tmp/polars-division-0.12.1")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    write_deltalake(root / "in", rows(IDS), configuration={"delta.enableChangeDataFeed": "true"})
    write_deltalake(root / "one", one(), configuration={"delta.enableChangeDataFeed": "true"})
    for engine, names in NAMES.items():
        for name in names:
            node(name, root, stored_on=engine).refresh(engine=engine)
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
