"""What a run with a margin check over open choices saves by running the check's
input once into a table that the check and the run read (#2792), in place of
the ordinal that keeps the two statements' choices alike.

    python scripts/bench/bench_margin_input.py [ROWS] [THREADS]

A double `SUM(x)` per group `g` with a threshold that no static bound decides,
over a `LIMIT` by a key `k` with ties, on DuckDB and on Polars, through
`Report.run`: before, as a run was before #2792 (the check and the run each
with the ordinal, the run marked on DuckDB and guard-free on Polars); now, the
input shared and the run with every check of its expressions.

Median of 5, seconds.
"""

import statistics
import sys
import time
from functools import partial

import ibis
import numpy as np
import pyarrow as pa
from ibis import _

import sverify as sv
from sverify.report import Report

ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
GROUPS = 1000

T = ibis.table({"id": "int64", "k": "int64", "g": "int64", "x": "float64"}, name="t")
REQUIRES = {"t": [_.x.notnull(), _.x.between(-10.0, 10.0)]}


def plan(n: int):
    top = T.order_by("k").limit(n)
    a = top.group_by("g").aggregate(s=top.x.sum())
    return a.filter(a.s > 1000.0)


PLANS = {"a LIMIT of half the rows": plan(ROWS // 2), "a LIMIT of a tenth": plan(ROWS // 10)}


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
    rng = np.random.default_rng(0)
    t = pa.table(
        {
            "id": pa.array(rng.permutation(ROWS), pa.int64()),
            "k": pa.array(rng.integers(0, 100, ROWS), pa.int64()),
            "g": pa.array(rng.integers(0, GROUPS, ROWS), pa.int64()),
            "x": pa.array(rng.uniform(-10, 10, ROWS), pa.float64()),
        }
    )
    print(
        f"DuckDB {duckdb.__version__}, Polars {pl.__version__}, {ROWS:,} rows, "
        f"{THREADS} threads; median of 5, s"
    )
    print("| plan | engine | before | now | ratio |")
    print("|---|---|---|---|---|")
    share = Report._share_margins
    for name, expr in PLANS.items():
        report = sv.verify(expr, requires=REQUIRES)
        assert report._margin_choices("duckdb") == "a LIMIT", "no margin check over a LIMIT"
        for engine in ("duckdb", "polars"):
            con = sv.connect(engine)
            con.put("t", t)
            got = []
            for shared in (False, True):
                Report._share_margins = share if shared else lambda *a, **k: None
                got.append(seconds(partial(report.run, con)))
            Report._share_margins = share
            a, b = got
            print(f"| {name} | {engine} | {a:.3f} | {b:.3f} | {a / b:.2f}× |")


if __name__ == "__main__":
    main()
