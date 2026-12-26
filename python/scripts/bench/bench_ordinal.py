"""What a run saves by leaving out the ordinal that keeps Lean's row order under
a lens that doesn't read the order (ruling 223 O2, ruling 300 Q4).

    python scripts/bench/bench_ordinal.py [ROWS] [THREADS]

Proved plans over a table `t` keyed on `id`, with ties on `g` and `v`, and a
dimension `d` on `g`, under the default (multiset) lens: top-N with and without
ties, a sort with ties, a window over ties, a join, a `DISTINCT` and a grouped
sum. Each runs on DuckDB, from Arrow and from Parquet, and on Polars, as a run
wrote it before ruling 300 Q4 and as it writes it now:

- DuckDB before: the ordinal (`rows="sequence"`) unless the report is exact
  (`Report._exact`, the former `_ordinal_free`); now: `rows="multiset"`.
- Polars before: `rows="sequence"`, which the former multiset path matched for
  joins, sorts, `DISTINCT` and windows; the grouped sum of an exact report ran
  as a multiset already. Now: `rows="multiset"`.

Median of 5, seconds.
"""

import statistics
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import Literal

import ibis
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from ibis import _

import sverify as sv
from sverify._scan import Scan
from sverify.engine import written_plan
from sverify_duckdb import engine as duckdb_engine
from sverify_polars import engine as polars_engine

Rows = Literal["sequence", "multiset"]

ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000_000
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
GROUPS = 1000

T = ibis.table({"id": "int64", "g": "int64", "v": "int64"}, name="t")
D = ibis.table({"g": "int64", "w": "int64"}, name="d")
KEYS = {"t": [_.id.notnull(), sv.unique("id")], "d": [_.g.notnull(), sv.unique("g")]}
PLANS = {
    "top-N by the key": T.order_by("id").limit(10),
    "top-N with ties": T.order_by("g").limit(10),
    "sort with ties": T.order_by("g"),
    "window over ties": T.mutate(n=ibis.row_number().over(group_by="g", order_by="v")),
    "join on a key": T.join(D, "g").select("id", "v", "w"),
    "distinct": T.select("g", "v").distinct(),
    "grouped sum": T.group_by("g").agg(s=T.v.sum()),
}


def seconds(run) -> float:
    run()
    times = []
    for _i in range(5):
        start = time.perf_counter()
        run()
        times.append(time.perf_counter() - start)
    return statistics.median(times)


def main() -> None:
    import duckdb
    import polars as pl

    from sverify_duckdb import database

    database.cursor().execute(f"SET threads = {THREADS}")
    t = pa.table(
        {
            # A shuffled key: the input is not in key order.
            "id": pa.array(np.random.default_rng(0).permutation(ROWS), pa.int64()),
            "g": pa.array([i % GROUPS for i in range(ROWS)], pa.int64()),
            "v": pa.array([i % 97 for i in range(ROWS)], pa.int64()),
        }
    )
    d = pa.table(
        {"g": pa.array(range(GROUPS), pa.int64()), "w": pa.array(range(GROUPS), pa.int64())}
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "t.parquet"
        pq.write_table(t, path)
        sources = {
            "Arrow": {"t": t, "d": d},
            "Parquet": {"t": Scan((str(path),), t.schema), "d": d},
        }
        print(
            f"DuckDB {duckdb.__version__}, Polars {pl.__version__}, {ROWS:,} rows, "
            f"{THREADS} threads; median of 5, s"
        )
        print("| plan | engine, input | before | now | ratio |")
        print("|---|---|---|---|---|")
        for name, expr in PLANS.items():
            reads = {"t", "d"} if name == "join on a key" else {"t"}
            report = sv.verify(expr, requires={t: KEYS[t] for t in reads})
            assert report.internal_plan is not None
            plan = written_plan(report.internal_plan)
            exact = report._exact
            before: Rows = "multiset" if exact else "sequence"
            for src, tables in sources.items():
                runs = [
                    partial(
                        duckdb_engine.run,
                        plan,
                        tables,
                        rows=rows,
                        deterministic=exact and rows == "multiset",
                    )
                    for rows in (before, "multiset")
                ]
                a, b = seconds(runs[0]), seconds(runs[1])
                print(f"| {name} | DuckDB, {src} | {a:.3f} | {b:.3f} | {a / b:.1f}× |")
            polars_before: Rows = "multiset" if exact and name == "grouped sum" else "sequence"
            runs = [
                partial(polars_engine.run, plan, {"t": t, "d": d}, rows=rows)
                for rows in (polars_before, "multiset")
            ]
            a, b = seconds(runs[0]), seconds(runs[1])
            print(f"| {name} | Polars, Arrow | {a:.3f} | {b:.3f} | {a / b:.1f}× |")


if __name__ == "__main__":
    main()
