"""Nodes with a list of integers, over sinks that sverify 0.13.0 from PyPI wrote on DuckDB and
Polars (#6737). `python -I nodes.py 0.13.0` with that release writes `tables-0.13.0/` beside this
file; tests/test_computed_lists_upgrade.py goes on from them."""

import shutil
import sys
import warnings
from pathlib import Path
from typing import Any

import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource

ENGINES = ("duckdb", "polars")
QUERIES = {
    "computed": "SELECT k, [n] AS o FROM w",
    "source": "SELECT k, l AS o FROM w",
    "cast": "SELECT k, CAST([n] AS INTEGER[]) AS o FROM w",
}


def rows(ks: list[int]) -> pa.Table:
    ints = pa.int32()
    return pa.table(
        {
            "k": pa.array(ks, pa.int64()),
            "n": pa.array([k if k % 3 else None for k in ks], ints),
            "l": pa.array([[k, None] if k % 2 else None for k in ks], pa.list_(ints)),
        }
    )


def node(name: str, root: Path) -> Any:
    """The node `name` over the source in `root`; its sink is a Delta table there."""
    source = DeltaSource(str(root / "in"), name="w")
    return source.pipe(sv.sql(QUERIES[name], name="w")).write(DeltaSink(str(root / name)))


if __name__ == "__main__":
    from importlib.metadata import version

    release = sys.argv[1]
    assert version("sverify") == release, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{release}"
    root = Path(f"/tmp/computed-lists-{release}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    for engine in ENGINES:
        (root / engine).mkdir(parents=True)
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(root / engine / "in", rows([1, 2, 3]), configuration=feed)
        for name in QUERIES:
            node(name, root / engine).refresh(engine=engine)
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
