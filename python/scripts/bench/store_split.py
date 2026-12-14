"""Row D of the store gate, restated by ruling 461 (D-a to D-f), and the
split of its growth by holder that ruling 461's H1 asks for (#3821, #4124).

    python scripts/bench/store_split.py [--sizes 1000000,4000000]
        [--batch 250000] [--parts A,change,batch,bench]
        [--engines duckdb,polars,spark] [--limit 256MB] [--json FILE]

Every case runs in a spawned process of its own, on `bench_store_bar.py`'s
pipelines and rows. A Delta source's rows are written by a child process, so
the driver never builds a batch, except in `bench`, which builds them in
the driver to measure that share. A static source holds its batches in the
driver, as its table.

Each case marks the process after its source and node are built, then
starts `tracemalloc` and samples, every 5 ms, its resident set, the Arrow
pool's allocation and on Spark the JVM's resident set. Its figures, in
bytes:

* `py_heap_peak`, `arrow_peak`: the Python heap's and the Arrow pool's peaks
  above the mark, over the refreshes;
* `tables`: what the source's own table grew by (#1945);
* `sverify` (D-a): `py_heap_peak + arrow_peak + read_peak - tables`, the
  read counted as a buffer the reader holds on sverify's behalf (where it
  is also in the Arrow pool, it counts twice: the figure errs high);
* `read_peak`: the most a Delta source's read (`DeltaSource.changes`,
  `snapshot`) added to the resident set while it ran;
* `duckdb` (`duckdb_memory()`), `jvm` and `jvm_peak` on Spark, `rss_peak` and
  `growth` (the resident set's peak above the mark, and what it keeps after
  a collection and both allocators' trims): the engine's side (D-e).

The parts:

* `A` (D-b, and H1's split by holder): four inserts of N/4, a refresh after
  each, for every pipeline on a static and a Delta source, `aggregate` and
  `distinct_n` with a `DeltaSink` too; on DuckDB `aggregate` and
  `aggregate_n` again under `--limit` as `memory_limit`.
* `change` (D-c): load N rows, refresh, insert 1,000, refresh again; the
  figures cover the second refresh alone.
* `batch` (H1): inserts of `--batch` rows up to N, a refresh after each:
  four refreshes at 1M, sixteen at 4M.
* `bench` (H1): protocol A without `tracemalloc` on `aggregate` and
  `aggregate_n`, DuckDB and Polars, with the batches built in the driver (as
  `bench_store_bar.py` does) and in a child.

Row D's result, for each row of `A` and `change`: `sverify` at the big N at
most 1.25 times the figure at the small one, or under 32 MB at both (D-d).
A case that fails, such as a refresh over its memory limit, fails its row
(D-e). A row whose ratio is within 5 % of 1.25 runs once more, and both
results are printed (D-f).

`--json FILE` appends one JSON object per case; `--from FILE` prints the
table from such a file.
"""

from __future__ import annotations

import contextlib
import ctypes
import gc
import importlib
import json
import multiprocessing as mp
import os
import sys
import tempfile
import threading
import time
import tracemalloc

import psutil
import pyarrow as pa

#: `bench_store_bar.py`, beside this script: Python puts a script's directory
#: on `sys.path`, and a spawned child imports this module the same way.
bar = importlib.import_module("bench_store_bar")

CHANGE = 1_000
ALL_PIPELINES = tuple(bar.PIPELINES)
VIEW_PIPELINES = ("aggregate", "aggregate_n", "distinct_n", "join")
SINK_PIPELINES = ("aggregate", "distinct_n")
LIMIT_PIPELINES = ("aggregate", "aggregate_n")
BENCH_PIPELINES = ("aggregate", "aggregate_n")


def rss() -> int:
    return psutil.Process().memory_info().rss


def rss_trimmed() -> int:
    """The resident set after a collection and both allocators' trims."""
    gc.collect()
    pa.default_memory_pool().release_unused()
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    return rss()


def jvm_rss() -> int:
    """The resident set of the Spark JVMs this process started, 0 if none."""
    total = 0
    with contextlib.suppress(psutil.Error):
        for p in psutil.Process().children(recursive=True):
            with contextlib.suppress(psutil.Error):
                if "java" in p.name():
                    total += p.memory_info().rss
    return total


class Monitor:
    """The highs, above the floor `mark` sets, of this process's resident set
    and the Arrow pool's allocation, and the JVMs' resident set, sampled every
    5 ms from a thread."""

    def __init__(self, jvm: bool) -> None:
        self.jvm = jvm
        self.jvm_high = 0
        self.on = True
        self.mark()
        threading.Thread(target=self._run, daemon=True).start()

    def mark(self) -> None:
        self.rss_floor = self.rss_high = rss()
        self.arrow_floor = self.arrow_high = pa.total_allocated_bytes()

    def _run(self) -> None:
        n = 0
        while self.on:
            self.rss_high = max(self.rss_high, rss())
            self.arrow_high = max(self.arrow_high, pa.total_allocated_bytes())
            if self.jvm and n % 20 == 0:  # listing the children costs more
                self.jvm_high = max(self.jvm_high, jvm_rss())
            n += 1
            time.sleep(0.005)


def _write(lake: str, n: int, start: int, create: bool) -> None:
    from deltalake import write_deltalake

    if create:
        cdf = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(lake, bar.orders(n, start), configuration=cdf)
    else:
        write_deltalake(lake, bar.orders(n, start), mode="append")


def write_in_child(lake: str, n: int, start: int, create: bool = False) -> None:
    p = mp.get_context("spawn").Process(target=_write, args=(lake, n, start, create))
    p.start()
    p.join()
    if p.exitcode != 0:
        raise RuntimeError(f"the writer failed (exit {p.exitcode})")


class Feed:
    """The orders source: a Delta table whose batches a child writes (or the
    driver, under `in_driver`), or a static source, which holds them."""

    def __init__(self, source: str, first: int, in_driver: bool) -> None:
        from sverify.io import DeltaSource, StaticSource

        self.source, self.in_driver = source, in_driver
        if source == "delta":
            self.lake = tempfile.mkdtemp()
            (_write if in_driver else write_in_child)(self.lake, first, 0, True)
            self.src = DeltaSource(self.lake, name="orders")
        else:
            self.src = StaticSource(bar.orders(first, 0), name="orders")

    def insert(self, n: int, start: int) -> None:
        from sverify.io import Changes

        if self.source == "static":
            self.src.apply(Changes(inserts=bar.orders(n, start)))
        else:
            (_write if self.in_driver else write_in_child)(self.lake, n, start, False)

    def tables(self) -> int:
        """The bytes the source keeps in the driver: a static source's table."""
        t = getattr(self.src, "table", None)
        return t.nbytes if isinstance(t, pa.Table) else 0


def node_for(name: str, src, sink: bool):
    from sverify.io import StaticSource

    transform = bar.PIPELINES[name]
    if name in ("join", "join_aggregate"):
        node = transform(src, StaticSource(bar.customers(), name="customers"))
    else:
        node = src.pipe(transform)
    if sink:  # another writer's table, which the first refresh replaces (ruling 449)
        from deltalake import write_deltalake

        from sverify.io import DeltaSink

        table = tempfile.mkdtemp() + "/out"
        write_deltalake(table, pa.table({"other": ["a"]}))
        node = node.write(DeltaSink(table))
    return node


def duckdb_bytes() -> int:
    from sverify import _duckdb

    try:
        row = (
            _duckdb.cursor()
            .execute("SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()")
            .fetchone()
        )
    except Exception:
        return 0
    return int(row[0]) if row else 0


def watch_reads(mon: Monitor, rec: dict) -> None:
    """Record in `rec["read_peak"]` the most a Delta source's read added to
    the resident set while it ran (`DeltaSource.changes`, `snapshot`)."""
    from sverify.io import DeltaSource

    rec["read_peak"] = 0
    for name in ("changes", "snapshot"):
        inner = getattr(DeltaSource, name)

        def call(self, *a, _inner=inner, **k):
            start = rss()
            high, mon.rss_high = mon.rss_high, start
            try:
                return _inner(self, *a, **k)
            finally:
                rec["read_peak"] = max(rec["read_peak"], mon.rss_high - start)
                mon.rss_high = max(high, mon.rss_high)

        setattr(DeltaSource, name, call)


def case(spec: dict, q: mp.Queue) -> None:
    """One case: `spec` names its part, pipeline, engine, size and options."""
    part, name, engine, n = spec["part"], spec["pipeline"], spec["engine"], spec["n"]
    traced = part != "bench"
    mon = Monitor(jvm=engine == "spark")
    rec: dict = {"seconds": []}
    if spec["source"] == "delta":
        watch_reads(mon, rec)
    if part == "change":
        feed = Feed(spec["source"], n, in_driver=False)
        node = node_for(name, feed.src, False)
        node.refresh(engine=engine)
        steps = [(CHANGE, n)]
    else:
        k = spec["batch"]
        feed = Feed(spec["source"], k, in_driver=spec.get("in_driver", False))
        node = node_for(name, feed.src, spec.get("sink", False))
        steps = [(0, 0)] + [(k, start) for start in range(k, n, k)]
    tables = feed.tables()
    base = rss_trimmed()
    if traced:
        tracemalloc.start()
    mon.mark()
    for rows, start in steps:
        if rows:
            feed.insert(rows, start)
        t = time.perf_counter()
        node.refresh(engine=engine)
        rec["seconds"].append(time.perf_counter() - t)
    if traced:
        rec["py_heap"], rec["py_heap_peak"] = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    rec["arrow_peak"] = mon.arrow_high - mon.arrow_floor
    rec["arrow"] = pa.total_allocated_bytes() - mon.arrow_floor
    rec["tables"] = feed.tables() - tables
    if traced:
        rec["sverify"] = (
            rec["py_heap_peak"] + rec["arrow_peak"] + rec.get("read_peak", 0) - rec["tables"]
        )
    rec["duckdb"] = duckdb_bytes() if engine == "duckdb" else None
    rec["rss_peak"] = mon.rss_high - mon.rss_floor
    rec["growth"] = rss_trimmed() - base
    if engine == "spark":
        rec["jvm"], rec["jvm_peak"] = jvm_rss(), mon.jvm_high
    mon.on = False
    q.put(rec)


def run(spec: dict) -> dict:
    """`spec` in a spawned process, under its `limit` (Spark: its heap)."""
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    limit = spec.get("limit") or (bar.spark_heap() if spec["engine"] == "spark" else None)
    saved = os.environ.get("SVERIFY_MEMORY_LIMIT")
    if limit:
        os.environ["SVERIFY_MEMORY_LIMIT"] = limit
    p = ctx.Process(target=case, args=(spec, q))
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
        return spec | {"failed": "over an hour"}
    if p.exitcode != 0:
        return spec | {"failed": f"failed (exit {p.exitcode})"}
    return spec | q.get()


def specs(parts: list[str], engines: list[str], sizes: list[int], batch: int, limit: str):
    """The cases of `parts`, both sizes of a row one after the other."""

    def both(**spec):
        for n in sizes:
            yield spec | {"n": n, "batch": spec.get("batch") or n // 4}

    for engine in engines:
        if "A" in parts:
            for name in ALL_PIPELINES:
                for source in ("static", "delta"):
                    yield from both(part="A", pipeline=name, engine=engine, source=source)
            for name in SINK_PIPELINES:
                yield from both(part="A", pipeline=name, engine=engine, source="delta", sink=True)
            if engine == "duckdb":
                for name in LIMIT_PIPELINES:
                    yield from both(
                        part="A", pipeline=name, engine=engine, source="delta", limit=limit
                    )
        if "change" in parts:
            for name in VIEW_PIPELINES:
                for source in ("static", "delta"):
                    yield from both(part="change", pipeline=name, engine=engine, source=source)
        if "batch" in parts:
            for name in VIEW_PIPELINES:
                yield from both(
                    part="batch", pipeline=name, engine=engine, source="delta", batch=batch
                )
        if "bench" in parts and engine != "spark":
            for name in BENCH_PIPELINES:
                for in_driver in (True, False):
                    yield from both(
                        part="bench",
                        pipeline=name,
                        engine=engine,
                        source="delta",
                        in_driver=in_driver,
                    )


def mb(v: float | None) -> str:
    return "" if v is None else f"{v / 2**20:,.0f}"


def label(r: dict) -> tuple[str, ...]:
    case = [r["source"]]
    if r.get("sink"):
        case.append("DeltaSink")
    if r["part"] == "batch":
        case.append(f"batch {r['batch']:,}")
    if r.get("limit"):
        case.append(f"memory_limit {r['limit']}")
    if r["part"] == "bench":
        case.append("batches in the driver" if r["in_driver"] else "batches in a child")
    if r.get("again"):
        case.append("run again")
    return (r["part"], r["pipeline"], r["engine"], ", ".join(case))


#: The keys of a case's spec, as `specs` makes them.
SPEC_KEYS = ("part", "pipeline", "engine", "source", "n", "batch", "sink", "limit", "in_driver")


#: Per part, the columns of its table; the first is the one its ratio is of.
COLUMNS = {
    "A": (
        "sverify",
        "py_heap_peak",
        "arrow_peak",
        "tables",
        "read_peak",
        "duckdb",
        "jvm_peak",
        "rss_peak",
        "growth",
    ),
    "change": (
        "sverify",
        "py_heap_peak",
        "arrow_peak",
        "read_peak",
        "duckdb",
        "jvm_peak",
        "rss_peak",
        "growth",
    ),
    "batch": (
        "sverify",
        "py_heap_peak",
        "arrow_peak",
        "read_peak",
        "duckdb",
        "jvm_peak",
        "rss_peak",
        "growth",
    ),
    "bench": ("growth", "rss_peak", "arrow_peak", "duckdb"),
}


#: Row D's bar (ruling 461, D-b and D-c), its floor (D-d) and its margin (D-f).
GROWTH = 1.25
FLOOR = 32 * 2**20
MARGIN = 0.05
#: The parts row D's bar applies to; the others split the growth.
GATED = ("A", "change")


def ratio(by_n: dict[int, dict]) -> float | None:
    """The `sverify` figure at the big N over the small, None where it fails."""
    ns = sorted(by_n)
    if len(ns) != 2 or any("failed" in by_n[n] for n in ns):
        return None
    a, b = (by_n[n]["sverify"] for n in ns)
    return b / a if a > 0 else (0.0 if b <= 0 else float("inf"))


def flat(by_n: dict[int, dict]) -> bool:
    """Under the floor at both sizes (D-d)."""
    return all("failed" not in r and r["sverify"] < FLOOR for r in by_n.values())


def verdict(by_n: dict[int, dict]) -> str:
    """Row D's result for one row: a case that fails, such as a refresh over its
    memory limit, fails the row (D-e)."""
    if any("failed" in r for r in by_n.values()):
        return "FAIL"
    if flat(by_n):
        return "pass (under 32 MB)"
    q = ratio(by_n)
    return "pass" if q is not None and q <= GROWTH else "FAIL"


def near(by_n: dict[int, dict]) -> bool:
    """Within 5 % of the bar and above the floor: run once more (D-f)."""
    q = ratio(by_n)
    return q is not None and not flat(by_n) and abs(q - GROWTH) <= MARGIN * GROWTH


def rows_of(recs: list[dict]) -> dict[tuple[str, ...], dict[int, dict]]:
    rows: dict[tuple[str, ...], dict[int, dict]] = {}
    for r in recs:
        rows.setdefault(label(r), {})[r["n"]] = r
    return rows


def table(recs: list[dict]) -> list[str]:
    """Per part, one line per row: each figure in MB at the small N → the big N,
    and for row D's parts the ratio of `sverify` and the result."""
    rows = rows_of(recs)
    out = []
    for part, cols in COLUMNS.items():
        mine = [(k, v) for k, v in rows.items() if k[0] == part]
        if not mine:
            continue
        gated = part in GATED
        tail = " | ratio | result |" if gated else " |"
        out += [
            "",
            f"| part | pipeline | engine | case | refreshes | {' | '.join(cols)}{tail}",
            "|" + "---|" * (5 + len(cols) + (2 if gated else 0)),
        ]
        for k, by_n in mine:
            ns = sorted(by_n)
            failed = [f"{n:,}: {by_n[n]['failed']}" for n in ns if "failed" in by_n[n]]
            if failed:
                result = " | FAIL |" if gated else " |"
                out.append(f"| {' | '.join(k)} | {'; '.join(failed)}{result}")
                continue
            refreshes = " → ".join(str(len(by_n[n]["seconds"])) for n in ns)
            cells = [" → ".join(mb(by_n[n].get(c)) for n in ns) for c in cols]
            line = f"| {' | '.join(k)} | {refreshes} | {' | '.join(cells)} |"
            if gated:
                q = ratio(by_n)
                line += f" {'' if q is None else f'{q:.2f}×'} | {verdict(by_n)} |"
            out.append(line)
    return out


def main(argv: list[str]) -> None:
    argv, sizes = bar.option(argv, "--sizes")
    argv, batch = bar.option(argv, "--batch")
    argv, parts = bar.option(argv, "--parts")
    argv, engines = bar.option(argv, "--engines")
    argv, limit = bar.option(argv, "--limit")
    argv, out = bar.option(argv, "--json")
    argv, given = bar.option(argv, "--from")
    if given:
        with open(given, encoding="utf-8") as f:
            recs = [json.loads(line) for line in f]
    else:
        recs = []
        cases = specs(
            (parts or "A,change,batch,bench").split(","),
            (engines or "duckdb,polars,spark").split(","),
            [int(float(s)) for s in (sizes or "1000000,4000000").split(",")],
            int(float(batch or 250_000)),
            limit or "256MB",
        )
        again = []

        def measure(spec: dict) -> None:
            rec = run(spec)
            recs.append(rec)
            print(json.dumps(rec), flush=True)
            if out:
                with open(out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")

        for spec in cases:
            measure(spec)
        for k, by_n in list(rows_of(recs).items()):
            if k[0] in GATED and near(by_n):
                again += [
                    {key: v for key, v in r.items() if key in SPEC_KEYS} | {"again": True}
                    for r in by_n.values()
                ]
        for spec in again:
            measure(spec)
    print("\n".join(table(recs)))


if __name__ == "__main__":
    main(sys.argv[1:])
