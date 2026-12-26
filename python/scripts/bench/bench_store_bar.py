"""#1329's bar for the incremental store, measured: the state each of four
representative pipelines keeps, against the data it has read.

    python scripts/bench/bench_store_bar.py [ROWS ...] [--engines duckdb,polars,spark]
        [--pipelines aggregate,join,windowed,distinct,distinct_n,aggregate_n]
        [--source static|delta] [--sink] [--json FILE]

Per pipeline, engine and size N: four inserts of N/4 rows through a node
(`StaticSource.pipe`, or a Delta table with its Change Data Feed under
`--source delta`), each followed by a refresh. With `--sink` the node is
written to a `DeltaSink` too, over another writer's table, which the first
refresh replaces and each later one updates. Each case runs in a
process of its own, twice:

* timed: the refresh of each insert, and the driver's peak memory
  (`ru_maxrss`) over the four, with no read of the state. After the last
  refresh it also splits the driver's memory: the sources' tables (every
  source keeps its whole table in the Python process, outside the bar,
  #1945), the Arrow memory pool's allocation (Arrow tables the driver
  built, such as a state held as Arrow; a source built from NumPy is
  outside it), the state location's files (`_parts.state_dir`, where
  Polars and Spark keep their parts), DuckDB's own memory
  (`duckdb_memory()`), the resident set's growth since before the sources
  were built (after a garbage collection, Arrow's `release_unused` and
  `malloc_trim`, so freed memory is not counted), and the residual of
  that growth the parts above leave unexplained. The timed run builds no
  Parquet of its own, and drops each batch once the source has it. The
  residual includes the engines' own libraries, loaded at the first
  refresh, a constant: compare it across N;
* sized: after each refresh, the view's state (`arrow_of(view.state)`): its
  rows, and its size as Parquet, against the Parquet size of the rows read
  so far. The worst of the four ratios and the last one are printed.

Spark's local session runs its executor in the driver's JVM, with the heap
`SVERIFY_MEMORY_LIMIT` gives it, else Spark's 1 GB default, in which the 4M join
runs out of memory. The bench gives the Spark cases' processes `SPARK_HEAP` (3 GB)
where it is unset, and prints it; the other engines' cases keep the caller's
value, since DuckDB reads it as its `memory_limit` (#2906).

The pipelines (#1329, "The bar for 1.0"):

* `aggregate`: a double `SUM`, `VAR` and `COUNT` per group of 1,000; the
  bar is O(groups), flat in N;
* `join`: orders to their customer (one match each); its state is the
  join's output, O(output);
* `windowed`: hourly sums under a watermark of two hours over a stream in
  time order; O(open window), flat in N;
* `distinct`: the distinct values of a column with 50,000 of them;
  O(distinct output);
* `distinct_n` and `aggregate_n`: `distinct` over `id` and a `SUM` and
  `COUNT` per `id // 2`, whose number of keys grows with N (ruling 415,
  B1): the driver's growth stays flat in N only where the state per group
  stays on the engine (#3746);
* `join_aggregate`: orders joined to their customer, then a double `SUM` and
  a `COUNT` per city (ruling 324, J3): the join's sides are what the pipeline
  stores, O(distinct (key, read) tuples), and the state O(cities).

The sized run also prints, per stored input, its rows against the distinct
tuples of the columns it keeps (ruling 324, J3), and for a view with a state
per group its groups and rows, the limb rows of exact double moments
included (reduction 8, #1447).

`--json FILE` appends one JSON object per case to `FILE`, the figures of
both runs in bytes and seconds, for `store_gate.py` to read (#3821).
"""

import contextlib
import ctypes
import gc
import io
import json
import multiprocessing as mp
import os
import resource
import sys
import tempfile
import time
from datetime import datetime, timedelta

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from ibis import _

import sverify as sv
from sverify import _exact_sum, _parts
from sverify._state import arrow_of
from sverify.io import Changes, StaticSource
from sverify_duckdb import database

#: Spark's driver heap where `SVERIFY_MEMORY_LIMIT` is unset (#2906), for the Spark
#: cases' processes only (DuckDB reads it as its `memory_limit`). The local session
#: runs the executor in the driver's JVM, whose heap is otherwise Spark's 1 GB default:
#: the 4M join runs out of it, and passes at 2 GB and 3 GB.
SPARK_HEAP = "3GB"
GROUPS = 1_000
CUSTOMERS = 10_000
DISTINCT = 50_000
T0 = datetime(2026, 1, 1)
#: One sample per second: an insert of N/4 rows spans N/4 seconds.
STEP = timedelta(seconds=1)


def orders(n: int, start: int) -> pa.Table:
    rng = np.random.default_rng(start)
    ids = np.arange(start, start + n, dtype=np.int64)
    return pa.table(
        {
            "id": ids,
            "g": ids % GROUPS,
            "customer": rng.integers(0, CUSTOMERS, n),
            "v": ids % DISTINCT,
            "amount": rng.random(n) * 1000.0,
            "ts": pa.array(
                (np.datetime64(T0) + ids * np.timedelta64(STEP)).astype("datetime64[us]")
            ),
        }
    )


def customers() -> pa.Table:
    return pa.table(
        {
            "customer": np.arange(CUSTOMERS, dtype=np.int64),
            "city": pa.array([f"city-{i % 1000}" for i in range(CUSTOMERS)]),
        }
    )


BOUNDS = [_.amount.between(0, 1000), _.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1)]


@sv.transform(requires={"orders": BOUNDS})
def aggregate(orders):
    return orders.group_by("g").aggregate(
        s=orders.amount.sum(), var=orders.amount.var(), n=orders.count()
    )


@sv.transform(requires={"customers": [sv.unique("customer")]})
def join(orders, customers):
    return orders.join(customers, "customer").select("id", "city", "amount")


@sv.transform(requires={"customers": [sv.unique("customer")], "orders": BOUNDS})
def join_aggregate(orders, customers):
    j = orders.join(customers, "customer")
    return j.group_by("city").aggregate(s=j.amount.sum(), n=j.count())


@sv.transform(requires={"orders": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
def windowed(orders):
    return orders.group_by(orders.ts.truncate("h").name("hour")).aggregate(
        s=orders.amount.sum(), n=orders.count()
    )


@sv.transform()
def distinct(orders):
    return orders.select("v").distinct()


@sv.transform()
def distinct_n(orders):
    return orders.select("id").distinct()


@sv.transform(requires={"orders": BOUNDS})
def aggregate_n(orders):
    return orders.group_by(k=orders.id // 2).aggregate(s=orders.amount.sum(), n=orders.count())


PIPELINES = {
    "aggregate": aggregate,
    "join": join,
    "windowed": windowed,
    "distinct": distinct,
    "distinct_n": distinct_n,
    "aggregate_n": aggregate_n,
    "join_aggregate": join_aggregate,
}


def parquet_bytes(t: pa.Table) -> int:
    buf = io.BytesIO()
    pq.write_table(t, buf)
    return buf.tell()


def case(
    name: str, engine: str, n: int, sized: bool, source: str, sink: bool, out: mp.Queue
) -> None:
    k = n // 4
    base = rss_trimmed()
    if source == "delta":
        from deltalake import write_deltalake

        from sverify.io import DeltaSource

        lake = tempfile.mkdtemp()
        cdf = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(lake, orders(k, 0), configuration=cdf)
        src = DeltaSource(lake, name="orders")

        def insert(batch: pa.Table) -> None:
            write_deltalake(lake, batch, mode="append")
    else:
        static = src = StaticSource(orders(k, 0), name="orders")

        def insert(batch: pa.Table) -> None:
            static.apply(Changes(inserts=batch))

    sources = [src]
    transform = PIPELINES[name]
    if name in ("join", "join_aggregate"):
        sources.append(StaticSource(customers(), name="customers"))
        node = transform(src, sources[1])
    else:
        node = src.pipe(transform)
    if sink:  # the stored node holds the stage
        from deltalake import write_deltalake

        from sverify.io import DeltaSink

        # Another writer's table: the first refresh replaces its rows, as a
        # replace after a conflict or a deploy does (ruling 449).
        table = tempfile.mkdtemp() + "/out"
        write_deltalake(table, pa.table({"other": ["a"]}))
        node = node.write(DeltaSink(table))
    # The sized run alone measures the data, so the timed run builds no
    # buffers of its own beyond the batches the source keeps.
    data = parquet_bytes(orders(k, 0)) if sized else 0
    times: list[float] = []
    sizes: list[tuple[int, int, int]] = []
    for i in range(4):
        if i:
            batch = orders(k, i * k)
            if sized:
                data += parquet_bytes(batch)
            insert(batch)
            del batch
        t = time.perf_counter()
        node.refresh(engine=engine)
        times.append(time.perf_counter() - t)
        if sized:
            assert node._stage is not None
            state = arrow_of(node._stage.view.state)
            sizes.append((state.num_rows, parquet_bytes(state), data))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kept = (inputs(node, sources), per_group(node)) if sized else ({}, None)
    out.put((times, peak, sizes, memory(sources, base), *kept))


def per_group(node) -> tuple[int, int, int] | None:
    """A view's state per group (`IncrementalView.groups`): its groups (own
    rows), its rows, and how many are limb rows of exact double moments
    (`_exact_sum.CODE` not NULL). None for a view without one."""
    held = node._stage.view.groups
    if held is None:
        return None
    groups = arrow_of(held)
    limbs = 0
    if _exact_sum.CODE in groups.schema.names:
        limbs = groups.num_rows - groups.column(_exact_sum.CODE).null_count
    return groups.num_rows - limbs, groups.num_rows, limbs


def inputs(node, sources: list) -> dict[str, tuple[int, int]]:
    """Per stored input of the pipeline (`Pipeline.inputs`): its rows in the store,
    and the distinct tuples of the columns it keeps (`Pipeline.kept`, all of them
    where it keeps all) over the rows read, the fundamental size (ruling 324, J3).
    A source the pipeline reads in place (ruling 328) or as its files has none."""
    pipe = node._stage.pipe
    out = {}
    for src in sources:
        t = src.name
        if t not in pipe.inputs:
            continue
        table = src.snapshot().table
        if not isinstance(table, pa.Table):
            table = (
                pa.table(table.to_pyarrow_table()) if hasattr(table, "to_pyarrow_table") else table
            )
        keep = sorted(getattr(pipe, "kept", {}).get(t, table.schema.names))
        distinct = table.select(keep).group_by(keep).aggregate([]).num_rows
        out[t] = (arrow_of(pipe.inputs[t][0]).num_rows, distinct)
    return out


def dir_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(root, f))
    return total


def rss_trimmed() -> int:
    """The resident set after a garbage collection and after both allocators
    hand freed memory back to the system: Arrow's pool (`release_unused`;
    jemalloc on Linux keeps freed pages otherwise) and, on glibc, the C heap
    (`malloc_trim`). What the process still holds, not an allocator's
    high-water mark."""
    gc.collect()
    pa.default_memory_pool().release_unused()
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    return rss_now()


def rss_now() -> int:
    """The resident set now, in bytes (Linux; 0 elsewhere)."""
    try:
        with open("/proc/self/statm", encoding="utf-8") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        return 0


def memory(sources: list, base: int) -> dict[str, int | None]:
    """Where the driver's memory is after the last refresh, against `base`,
    the resident set before the case built its sources: the growth, and the
    residual that the sources, the Arrow pool and DuckDB leave unexplained."""
    source = sum(s.table.nbytes for s in sources if isinstance(getattr(s, "table", None), pa.Table))
    rss = rss_trimmed()
    try:
        row = (
            database.cursor()
            .execute("SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()")
            .fetchone()
        )
        duck = row[0] if row else 0
    except Exception:
        duck = 0
    arrow = pa.total_allocated_bytes()
    duck = int(duck)
    growth = rss - base if rss and base else None
    return {
        "tables": source,
        "arrow": arrow,
        "files": dir_bytes(_parts.state_dir()) if "://" not in _parts.state_dir() else None,
        "duckdb": duck,
        "growth": growth,
        "residual": None if growth is None else growth - source - arrow - duck,
    }


def spark_heap() -> str:
    """The Spark cases' heap: the caller's `SVERIFY_MEMORY_LIMIT`, else `SPARK_HEAP`."""
    return os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip() or SPARK_HEAP


def run(
    name: str, engine: str, n: int, sized: bool, source: str, sink: bool = False
) -> tuple | str:
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=case, args=(name, engine, n, sized, source, sink, q))
    # The spawned process copies the environment as it starts: the heap for a Spark
    # case only, and the caller's value back before any other case starts.
    saved = os.environ.get("SVERIFY_MEMORY_LIMIT")
    if engine == "spark":
        os.environ["SVERIFY_MEMORY_LIMIT"] = spark_heap()
    try:
        p.start()
    finally:
        if saved is None:
            os.environ.pop("SVERIFY_MEMORY_LIMIT", None)
        else:
            os.environ["SVERIFY_MEMORY_LIMIT"] = saved
    p.join(3600)
    if p.is_alive():
        p.kill()
        p.join()
        return "over an hour"
    if p.exitcode != 0:
        return f"failed (exit {p.exitcode})"
    return q.get()


def measure(name: str, engine: str, n: int, source: str, sink: bool = False) -> dict:
    """One case, timed and sized, each in a process of its own: its figures
    in bytes and seconds, or `failed` saying why."""
    rec: dict = {
        "protocol": "A",
        "pipeline": name,
        "engine": engine,
        "rows": n,
        "source": source,
        "sink": sink,
    }
    timed = run(name, engine, n, False, source, sink)
    sized = run(name, engine, n, True, source, sink)
    if isinstance(timed, str) or isinstance(sized, str):
        rec["failed"] = timed if isinstance(timed, str) else sized
        return rec
    times, peak, _, mem, _, _ = timed
    rec |= {
        "seconds": times,
        # Bytes: `ru_maxrss` is bytes on macOS and KB on Linux.
        "peak": peak * (1 if sys.platform == "darwin" else 1024),
        **mem,
        "state_rows": sized[2][-1][0],
        "ratios": [b / d for _, b, d in sized[2]],
        "inputs": sized[4],
        "per_group": sized[5],
    }
    return rec


def mb(v: int | None) -> str:
    return "n/a" if v is None else f"{v / 2**20:.0f}"


def row(rec: dict) -> str:
    """`rec` as rows of the table `main` prints."""
    head = f"| {rec['pipeline']} | {rec['engine']} | {rec['rows']:,} |"
    if "failed" in rec:
        return f"{head} {rec['failed']} |"
    ratios = rec["ratios"]
    lines = [
        f"{head} {rec['state_rows']:,} | {max(ratios):.4f}, {ratios[-1]:.4f} "
        f"| {', '.join(f'{t:.2f}' for t in rec['seconds'])} | {mb(rec['peak'])} "
        f"| {mb(rec['tables'])} | {mb(rec['arrow'])} | {mb(rec['files'])} "
        f"| {mb(rec['duckdb'])} | {mb(rec['growth'])} | {mb(rec['residual'])} |"
    ]
    for t, (stored, distinct) in rec["inputs"].items():
        lines.append(f"|   input {t}: {stored:,} rows stored, {distinct:,} distinct read tuples |")
    if rec["per_group"] is not None:
        g, total, limbs = rec["per_group"]
        lines.append(
            f"|   state per group: {g:,} groups, {total:,} rows "
            f"({limbs:,} limb rows), {total / max(g, 1):.1f} per group |"
        )
    return "\n".join(lines)


HEADER = (
    "| pipeline | engine | N | state rows (last) | state / data: worst, last "
    "| refresh s (each of 4) | driver peak MB | source MB | Arrow pool MB "
    "| state files MB | DuckDB MB | RSS growth MB | residual MB |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|---|"
)


def option(argv: list[str], name: str) -> tuple[list[str], str | None]:
    """`argv` without `name VALUE`, and VALUE (None where absent)."""
    if name not in argv:
        return argv, None
    i = argv.index(name)
    return argv[:i] + argv[i + 2 :], argv[i + 1]


def main(argv: list[str]) -> None:
    argv, engines = option(argv, "--engines")
    argv, pipelines = option(argv, "--pipelines")
    argv, source = option(argv, "--source")
    argv, out = option(argv, "--json")
    sink = "--sink" in argv
    argv = [a for a in argv if a != "--sink"]
    sizes = [int(float(a)) for a in argv] or [10**6, 4 * 10**6]
    engine_list = (engines or "duckdb,polars,spark").split(",")
    if "spark" in engine_list:
        print(f"Spark's driver heap: {spark_heap()} (the Spark cases only)")
    print(HEADER)
    for n in sizes:
        for name in (pipelines or ",".join(PIPELINES)).split(","):
            for engine in engine_list:
                rec = measure(name, engine, n, source or "static", sink)
                print(row(rec), flush=True)
                if out:
                    with open(out, "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
