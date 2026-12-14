"""How much memory Polars's streaming engine takes to scan and to sink a
Parquet file, against the file's rows (#4125, ruling 453;
`polars-streaming-parquet-memory`).

One measurement a process: the script writes `ROWS` rows of
`sverify_dev.input_held` to a file, then runs one operation over it and prints
the private memory (USS) it added at its peak and the seconds it took. Run each
size and mode in a fresh process, so one run's allocator state does not carry
into the next:

    for n in 1000000 8000000; do
      for mode in count semi copy_sink anti_sink; do
        python engines/polars/probes/streaming_parquet_memory.py $n $mode
      done
    done

Modes: `count` (`select(len())`), `semi` (a semi-join to 1,000 of the rows,
collected), `copy_sink` (the file sunk to another file) and `anti_sink` (an
anti-join to 1,000 rows, sunk: what a delete that rewrites the input does).
`--low-memory` passes `low_memory=True` to `scan_parquet`, the one setting
scoped to a scan. `POLARS_ROW_GROUP_PREFETCH_SIZE` and
`POLARS_STREAMING_CHUNK_SIZE` in the environment set the process-wide ones;
`--prefetch N` sets the first in this process, after Polars is imported and
the file written, to show when Polars reads it.
Needs `psutil`, and `python/tools` on `PYTHONPATH`.
"""

from __future__ import annotations

import argparse
import gc
import os
import tempfile
import threading
import time

import polars as pl
import psutil

from sverify_dev.input_held import rows

KEYS = ["id", "cust", "amount", "qty"]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("rows", type=int)
    p.add_argument("mode", choices=["count", "semi", "copy_sink", "anti_sink"])
    p.add_argument("--low-memory", action="store_true")
    p.add_argument(
        "--prefetch",
        type=int,
        help="set POLARS_ROW_GROUP_PREFETCH_SIZE in this process, just before the query",
    )
    a = p.parse_args()
    d = tempfile.mkdtemp()
    src = f"{d}/in.parquet"
    pl.from_arrow(rows(0, a.rows)).lazy().sink_parquet(src, engine="streaming")
    keys = pl.from_arrow(rows(0, 1000)).lazy()
    gc.collect()
    proc = psutil.Process()
    peak = [0]

    def sample() -> None:
        while True:
            peak[0] = max(peak[0], proc.memory_full_info().uss)
            time.sleep(0.002)

    threading.Thread(target=sample, daemon=True).start()
    time.sleep(0.05)
    base = proc.memory_full_info().uss
    peak[0] = base
    if a.prefetch:
        os.environ["POLARS_ROW_GROUP_PREFETCH_SIZE"] = str(a.prefetch)
    start = time.perf_counter()
    lf = pl.scan_parquet(src, low_memory=a.low_memory)
    if a.mode == "count":
        lf.select(pl.len()).collect(engine="streaming")
    elif a.mode == "semi":
        lf.join(keys, on=KEYS, how="semi").collect(engine="streaming")
    elif a.mode == "copy_sink":
        lf.sink_parquet(f"{d}/out.parquet", engine="streaming")
    else:
        lf.join(keys, on=KEYS, how="anti").sink_parquet(f"{d}/out.parquet", engine="streaming")
    took = time.perf_counter() - start
    low = (" low_memory" if a.low_memory else "") + (
        f" prefetch={a.prefetch} (set late)" if a.prefetch else ""
    )
    print(f"{a.rows} {a.mode}{low}: USS +{(peak[0] - base) / 2**20:.0f} MB, {took:.2f} s")


if __name__ == "__main__":
    main()
