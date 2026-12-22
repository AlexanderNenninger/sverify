"""#4665 (ruling 485): the cost of an integer SUM's wide contribution; with
`--decimal`, a DECIMAL(18, 2) SUM's (#4756, ruling 489).

    python bench_int_sum.py [--engines duckdb,polars,spark] [--rows 1000000]
        [--groups 10000] [--batches 10000,100000] [--repeat 5] [--decimal]

`WIDE_OFF=1` keeps a decimal SUM off the state's decided sums
(`_linear.decides`), so it is computed at its state's type and the view takes
the whole-input check, as before ruling 489.

Per engine and batch size, in a process of its own: a view
`group_by(g).aggregate(s=x.sum())` over ROWS rows in GROUPS groups is built,
then REPEAT batches of BATCH inserted rows are each refreshed and timed. Prints
the median refresh time and the process's peak RSS (`ru_maxrss`).
"""

import argparse
import multiprocessing as mp
import os
import resource
import statistics
import sys
import time


def case(engine, rows, groups, batch, repeat, decimal, q):
    from decimal import Decimal

    import numpy as np
    import pyarrow as pa
    from ibis import _

    import sverify as sv
    from sverify.io import Changes, StaticSource

    if os.environ.get("WIDE_OFF"):
        from sverify import _linear

        real = _linear.decides
        _linear.decides = lambda m: real(m) and not m.state.is_decimal()
    rng = np.random.default_rng(0)
    top = Decimal(10**6) if decimal else 10**6

    def table(n, start):
        ids = np.arange(start, start + n)
        x = rng.integers(-(10**8), 10**8, n)
        col = (
            pa.array([Decimal(int(v)) / 100 for v in x], pa.decimal128(18, 2))
            if decimal
            else x // 100
        )
        return pa.table({"id": ids, "g": ids % groups, "x": col})

    # A decimal column takes no bound: with one, 2^63 rows of it fit the
    # SUM's DECIMAL(28, 2), the report assumes nothing, and there is no
    # whole-input check to drop.
    bounds = [_.x.notnull()] if decimal else [_.x.notnull(), _.x.between(-top, top)]

    @sv.transform(requires={"t": bounds})
    def sums(t):
        return t.group_by("g").aggregate(s=t.x.sum(), n=t.count())

    src = StaticSource(table(rows, 0), name="t")
    node = src.pipe(sums)
    node.refresh(engine=engine)
    times = []
    checked = 0
    start = rows
    for _i in range(repeat):
        src.apply(Changes(inserts=table(batch, start)))
        start += batch
        t0 = time.perf_counter()
        r = node.refresh(engine=engine)
        times.append(time.perf_counter() - t0)
        assert r.outcome != "held", str(r)
        checked += "every input row checked" in str(r)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = rss / 1024 if sys.platform != "darwin" else rss / 2**20
    q.put((statistics.median(times), min(times), max(times), rss_mb, checked))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--engines", default="duckdb,polars,spark")
    p.add_argument("--rows", type=int, default=10**6)
    p.add_argument("--groups", type=int, default=10**4)
    p.add_argument("--batches", default="10000,100000")
    p.add_argument("--repeat", type=int, default=5)
    p.add_argument("--decimal", action="store_true")
    a = p.parse_args()
    ctx = mp.get_context("spawn")
    print(
        f"label={os.environ.get('LABEL', '')} rows={a.rows} groups={a.groups} decimal={a.decimal}"
    )
    print("| engine | batch | median s | min s | max s | peak RSS MB | whole-input checks |")
    print("|---|---|---|---|---|---|---|")
    for engine in a.engines.split(","):
        for batch in map(int, a.batches.split(",")):
            q = ctx.Queue()
            pr = ctx.Process(
                target=case, args=(engine, a.rows, a.groups, batch, a.repeat, a.decimal, q)
            )
            pr.start()
            pr.join()
            med, lo, hi, rss, checked = q.get() if pr.exitcode == 0 else (float("nan"),) * 5
            print(
                f"| {engine} | {batch:,} | {med:.3f} | {lo:.3f} | {hi:.3f} | {rss:.0f} "
                f"| {checked} of {a.repeat} |",
                flush=True,
            )


if __name__ == "__main__":
    main()
