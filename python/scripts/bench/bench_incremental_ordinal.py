"""What an incremental view saves by running its plans without the ordinal that
keeps Lean's row order, under a lens that doesn't read the order (ruling 300
Q4, #2759).

    python scripts/bench/bench_incremental_ordinal.py [ROWS] [THREADS]

Views over a table `t` keyed on `id`, with ties on `g`, and a dimension `d` on
`g`: a join on a key, a grouped sum, and a window sum over each `g`. Each is
built (its first run over all of `t`) and then given a batch of 1 % of `t`'s
rows inserted, on DuckDB and on Polars: before, as a view ran its plans before
#2759 (`rows="sequence"`, the runner's default); now, without the ordinal.

Median of 3, seconds.
"""

import statistics
import sys
import time
from typing import Any, Literal

import ibis
import numpy as np
import pyarrow as pa

import sverify as sv
from sverify import incremental
from sverify.incremental import Pipeline
from sverify.io import Changes

Rows = Literal["sequence", "multiset"]

ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
GROUPS = 1000

T = ibis.table({"id": "int64", "g": "int64", "v": "int64"}, name="t")
D = ibis.table({"g": "int64", "w": "int64"}, name="d")
VIEWS = {
    "join on a key": T.join(D, "g").select("id", "v", "w"),
    "grouped sum": T.group_by("g").agg(s=T.v.sum()),
    "window sum": T.mutate(s=T.v.sum().over(group_by="g")),
}


def table(n: int, start: int = 0) -> pa.Table:
    ids = np.random.default_rng(start).permutation(n) + start
    return pa.table(
        {
            "id": pa.array(ids, pa.int64()),
            "g": pa.array(ids % GROUPS, pa.int64()),
            "v": pa.array(ids % 97, pa.int64()),
        }
    )


RUN_PLAN = incremental._run_plan


def run(expr, engine: str, rows: Rows, t: pa.Table, d: pa.Table, batch: pa.Table) -> tuple:
    """The view built and given `batch`, with every plan run under `rows`."""
    con = sv.connect("duckdb")
    con.put("t", t)
    con.put("d", d)

    def run_plan(*args: Any, **kw: Any) -> Any:
        kw["rows"] = rows
        return RUN_PLAN(*args, **kw)

    incremental._run_plan = run_plan
    start = time.perf_counter()
    view = Pipeline(con, engine).view("v", expr)
    built = time.perf_counter() - start
    start = time.perf_counter()
    view.apply({"t": Changes(inserts=batch)})
    applied = time.perf_counter() - start
    return built, applied, view.strategy


def main() -> None:
    import duckdb
    import polars as pl

    from sverify_duckdb import database

    database.cursor().execute(f"SET threads = {THREADS}")
    t = table(ROWS)
    batch = table(ROWS // 100, start=ROWS)
    d = pa.table(
        {"g": pa.array(range(GROUPS), pa.int64()), "w": pa.array(range(GROUPS), pa.int64())}
    )
    print(
        f"DuckDB {duckdb.__version__}, Polars {pl.__version__}, {ROWS:,} rows, a batch of "
        f"{batch.num_rows:,}, {THREADS} threads; median of 3, s"
    )
    print("| view | engine | step | before | now | ratio |")
    print("|---|---|---|---|---|---|")
    for name, expr in VIEWS.items():
        for engine in ("duckdb", "polars"):
            got = {}
            for rows in ("sequence", "multiset"):
                runs = [run(expr, engine, rows, t, d, batch) for _ in range(3)]
                got[rows] = [statistics.median(r[i] for r in runs) for i in (0, 1)]
            strategy = runs[0][2]
            for i, step in enumerate(("build", f"batch ({strategy})")):
                a, b = got["sequence"][i], got["multiset"][i]
                print(f"| {name} | {engine} | {step} | {a:.3f} | {b:.3f} | {a / b:.1f}× |")


if __name__ == "__main__":
    main()
