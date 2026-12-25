"""The incremental store's 1.0 gate, measured: every row of ruling 422 on
DuckDB, Polars and Spark, on one commit, with row D as ruling 461 restates
it, and a table of the results (#3821, #4124).

    python scripts/bench/store_gate.py [--engines duckdb,polars,spark]
        [--only A,B,K,H] [--sizes 1000000,4000000] [--json FILE] [--from FILE]

Run it on homelab with every slot held, against CI's `substrait-check` for
the commit. Each case runs in a spawned process of its own, on
`bench_store_bar.py`'s pipelines and rows. A Delta source's rows are written
by a child process, so the driver builds no batch of its own (H's `bench`
part excepted); a static source holds its batches, as its table.

* A, protocol A: four inserts of N/4 rows, each followed by a refresh, at 1M
  and 4M rows, for every pipeline on a static and a Delta source, and
  `aggregate` and `distinct_n` with a `DeltaSink` attached; on DuckDB,
  `aggregate` and `aggregate_n` once more under a `memory_limit` of
  `LIMIT`. Then the fixed change: load N rows, refresh, insert 1,000 and
  refresh again, on the view pipelines (`VIEW_PIPELINES`).
* B, protocol B, `sverify_dev.input_held`: load N rows, refresh, change 1,000
  rows, refresh again. The direct source inserts and deletes, the append
  source inserts. N is 4M and 8M on DuckDB and Polars, 1M and 4M on Spark.
* K, the correctness tests of the measured paths, on the three engines.
* H, ruling 461's H1, the split of the driver's growth, with no bar: inserts
  of 250,000 rows at four and sixteen refreshes, and protocol A on
  `aggregate` and `aggregate_n` with the batches built in the driver and in
  a child (the bench's own share).

A case marks the process once its source and node are built, then starts
`tracemalloc` and samples, every 5 ms, its resident set, the Arrow pool's
allocation and on Spark the JVM's resident set. Its figures, in bytes:
`py_heap_peak` and `arrow_peak`, the Python heap's and the Arrow pool's peaks
above the mark; `read_peak`, the most a Delta source's read
(`DeltaSource.changes`, `snapshot`) added to the resident set while it ran;
`tables`, what the source's own table grew by (#1945); and the engine's
side: `duckdb` (`duckdb_memory()`), `jvm_peak` on Spark, `rss_peak` and
`growth` (the resident set's peak above the mark, and what it keeps after
a collection and both allocators' trims).

The rows of the table:

* S: the state's rows over the rows read, at 4M at most the figure at 1M,
  for `aggregate`, `windowed`, `distinct` and `join_aggregate` (`join`
  keeps its output and is reported with no bar).
* D (ruling 461, D-a to D-e): sverify's own memory in the driver,
  `py_heap_peak + arrow_peak + read_peak - tables` (a read whose buffer is
  also in the Arrow pool counts twice: the figure errs high). Under
  protocol A, the figure at 4M at most 1.25 times the figure at 1M; at the
  fixed change, the figure of its refresh after a load of 4M at most 1.25
  times the one after 1M. A figure under 32 MB at both sizes passes as
  flat. The engine's side is printed beside it with no bar; a case that
  fails, such as a refresh over its memory limit, fails its row.
* C: the peak a 1,000-row change adds, at the larger N at most 1.25 times
  the figure at the smaller.
* K: the tests' outcome per engine.
* T: the refreshes' seconds, with no bar.

A row within 5 % of its bar is run once more, and both figures are
printed. `--json FILE` keeps every case's figures, each as its case ends; `--from
FILE` prints the table from such a file without running anything.
"""

from __future__ import annotations

import contextlib
import ctypes
import gc
import importlib
import json
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from collections.abc import Callable
from pathlib import Path

import psutil
import pyarrow as pa

#: `bench_store_bar.py`, beside this script: Python puts a script's directory
#: on `sys.path`, and a spawned child imports this module the same way.
bar = importlib.import_module("bench_store_bar")

ENGINES = ("duckdb", "polars", "spark")
#: Protocol A's sizes, and protocol B's per engine (ruling 422, C).
SIZES_A = (1_000_000, 4_000_000)
SIZES_B = {"duckdb": (4_000_000, 8_000_000), "polars": (4_000_000, 8_000_000)}
SIZES_B_SPARK = (1_000_000, 4_000_000)
#: The size bar's pipelines; `join` keeps its output and has no bar.
S_PIPELINES = ("aggregate", "windowed", "distinct", "join_aggregate")
SINK_PIPELINES = ("aggregate", "distinct_n")
#: The fixed change's pipelines (ruling 461, D-c), and H's.
VIEW_PIPELINES = ("aggregate", "aggregate_n", "distinct_n", "join")
#: DuckDB's runs under a low `memory_limit` (ruling 461, H1 and D-e).
LIMIT_PIPELINES = ("aggregate", "aggregate_n")
LIMIT = "256MB"
#: H's fixed batch, and the pipelines of its bench share.
BATCH = 250_000
BENCH_PIPELINES = ("aggregate", "aggregate_n")
#: Protocol B's changes: (source kind, delete).
CHANGES = (("direct", False), ("direct", True), ("append", False))
CHANGE = 1_000
GROWTH = 1.25
MARGIN = 0.05
#: Row D's floor (ruling 461, D-d).
FLOOR = 32 * 2**20
#: The tests of the measured paths (ruling 422, K), each run on every engine
#: its parameters name.
K_TESTS = {
    "a failed refresh leaves the input and state (P4)": [
        "tests/test_direct_source.py::test_a_refresh_that_fails_after_the_input_changed_leaves_it_as_it_was",
        "tests/test_direct_source.py::test_a_delete_of_a_missing_row_is_refused_and_changes_nothing",
    ],
    "a fresh and a resumed build agree (G3)": [
        "tests/test_exact_sum.py::test_a_fresh_and_a_resumed_build_agree",
    ],
    "a resumed job and one that never stopped agree": [
        "tests/test_exact_sum.py::test_a_job_resumed_from_a_delta_sink_stays_exact",
    ],
    "the direct source's assertions (P5)": ["tests/test_direct_source.py"],
}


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
        from sverify.io import Changes, StaticSource

        if isinstance(self.src, StaticSource):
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
    from sverify_duckdb import database

    try:
        row = (
            database.cursor()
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
    """One case of A or H: `spec` names its protocol, pipeline, engine, size
    and options."""
    protocol, name, engine, n = spec["protocol"], spec["pipeline"], spec["engine"], spec["rows"]
    traced = protocol != "bench"
    mon = Monitor(jvm=engine == "spark")
    rec: dict = {"seconds": []}
    if spec["source"] == "delta":
        watch_reads(mon, rec)
    if protocol == "change":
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
        rec["py_heap_peak"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    rec["arrow_peak"] = mon.arrow_high - mon.arrow_floor
    rec["tables"] = feed.tables() - tables
    if traced:
        rec["sverify"] = (
            rec["py_heap_peak"] + rec["arrow_peak"] + rec.get("read_peak", 0) - rec["tables"]
        )
    rec["duckdb"] = duckdb_bytes() if engine == "duckdb" else None
    rec["rss_peak"] = mon.rss_high - mon.rss_floor
    rec["growth"] = rss_trimmed() - base
    if engine == "spark":
        rec["jvm_peak"] = mon.jvm_high
    mon.on = False
    if protocol == "A" and not spec.get("sink"):
        from sverify._state import arrow_of

        assert node._stage is not None
        rec["state_rows"] = arrow_of(node._stage.view.state).num_rows
    q.put(rec)


def spawned(target: Callable, args: tuple, engine: str, limit: str | None) -> dict:
    """`target(*args, q)` in a spawned process, under `limit` as
    `SVERIFY_MEMORY_LIMIT` (on Spark, its heap where none is given): what it
    puts on `q`, or why it failed."""
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    limit = limit or (bar.spark_heap() if engine == "spark" else None)
    saved = os.environ.get("SVERIFY_MEMORY_LIMIT")
    if limit:
        os.environ["SVERIFY_MEMORY_LIMIT"] = limit
    p = ctx.Process(target=target, args=(*args, q))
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
        return {"failed": "over an hour"}
    if p.exitcode != 0:
        return {"failed": f"failed (exit {p.exitcode})"}
    got: dict = q.get()
    return got


def run(spec: dict) -> dict:
    """One case of A or H, logged."""
    return _logged(spec | spawned(case, (spec,), spec["engine"], spec.get("limit")))


def protocol_a(engines: list[str], sizes: tuple[int, ...]) -> list[dict]:
    """A: protocol A, its runs under a memory limit, and the fixed change."""

    def both(**spec):
        return [run(spec | {"rows": n, "batch": n // 4}) for n in sizes]

    out = []
    for engine in engines:
        for source in ("static", "delta"):
            for name in bar.PIPELINES:
                out += both(protocol="A", pipeline=name, engine=engine, source=source)
        for name in SINK_PIPELINES:
            out += both(protocol="A", pipeline=name, engine=engine, source="delta", sink=True)
        if engine == "duckdb":
            for name in LIMIT_PIPELINES:
                out += both(protocol="A", pipeline=name, engine=engine, source="delta", limit=LIMIT)
        for source in ("static", "delta"):
            for name in VIEW_PIPELINES:
                out += both(protocol="change", pipeline=name, engine=engine, source=source)
    return out


def split(engines: list[str], sizes: tuple[int, ...]) -> list[dict]:
    """H: the fixed batch at more refreshes, and the bench's own share."""
    out = []
    for engine in engines:
        for name in VIEW_PIPELINES:
            spec = {"protocol": "batch", "pipeline": name, "engine": engine, "source": "delta"}
            out += [run(spec | {"rows": n, "batch": min(BATCH, n // 4)}) for n in sizes]
        if engine == "spark":
            continue
        for name in BENCH_PIPELINES:
            for in_driver in (True, False):
                spec = {"protocol": "bench", "pipeline": name, "engine": engine}
                spec |= {"source": "delta", "in_driver": in_driver}
                out += [run(spec | {"rows": n, "batch": n // 4}) for n in sizes]
    return out


def _held(engine: str, kind: str, n: int, delete: bool, out: mp.Queue) -> None:
    from sverify_dev import input_held

    out.put(input_held.main(engine, kind, n, delete=delete))


def change(engine: str, kind: str, n: int, delete: bool) -> dict:
    """One protocol B case in a process of its own."""
    rec = {"protocol": "B", "engine": engine, "kind": kind, "rows": n}
    rec["change"] = "delete" if delete else "insert"
    got = spawned(_held, (engine, kind, n, delete), engine, None)
    return got if "failed" not in got else rec | got


def protocol_b(engines: list[str]) -> list[dict]:
    return [
        _logged(change(engine, kind, n, delete))
        for engine in engines
        for kind, delete in CHANGES
        for n in SIZES_B.get(engine, SIZES_B_SPARK)
    ]


def tests(engines: list[str]) -> list[dict]:
    """K: each group of tests on each engine, by its `engine` parameter. An
    expected failure counts as a failure: the gate passes only on a fix."""
    out = []
    for name, ids in K_TESTS.items():
        for engine in engines:
            r = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--runxfail"]
                + ["-k", engine, *ids],
                cwd=Path(__file__).resolve().parents[2],
                capture_output=True,
                text=True,
            )
            last = (r.stdout.strip().splitlines() or ["no output"])[-1]
            rec = {"protocol": "K", "test": name, "engine": engine, "rc": r.returncode}
            out.append(_logged(rec | {"summary": last}))
    return out


#: Where `--json` keeps each case's figures as it ends, so a run stopped
#: short keeps the cases it finished.
OUT: Path | None = None


def _logged(rec: dict) -> dict:
    print(json.dumps(rec), flush=True)
    if OUT is not None:
        with OUT.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    return rec


def verdict(small: float | None, big: float | None, bar_: float) -> tuple[str, bool]:
    """Whether `big` is within `bar_` times `small`, and whether it is
    within `MARGIN` of that bar."""
    if small is None or big is None:
        return "no figure", False
    limit = bar_ * small
    ok = big <= limit
    near = abs(big - limit) <= MARGIN * abs(limit)
    return ("pass" if ok else "FAIL"), near


def d_verdict(small: int, big: int) -> tuple[str, bool]:
    """Row D's result (ruling 461, D-b to D-d): under the floor at both sizes
    passes as flat, else as `verdict`."""
    if small < FLOOR and big < FLOOR:
        return "pass (under 32 MB)", False
    return verdict(small, big, GROWTH)


def _pairs(recs: list[dict], key: Callable[[dict], tuple]) -> dict[tuple, list[dict]]:
    by: dict[tuple, list[dict]] = {}
    for r in recs:
        by.setdefault(key(r), []).append(r)
    # A key measured at one size only (a run stopped short) has no row.
    return {k: sorted(v, key=lambda r: r["rows"]) for k, v in by.items() if len(v) >= 2}


def mb(v: float | None) -> str:
    return "n/a" if v is None else f"{v / 2**20:,.0f}"


def line(row: str, case: str, engine: str, small: dict, big: dict, *cells: str) -> str:
    """A row of the table: the case at its two sizes, then `cells`."""
    sizes = [f"{small['rows']:,}", f"{big['rows']:,}"]
    return "| " + " | ".join([row, case, engine, *sizes, *cells]) + " |"


def case_name(r: dict) -> str:
    parts = [r["pipeline"], r["source"]]
    if r.get("sink"):
        parts.append("DeltaSink")
    if r.get("limit"):
        parts.append(f"memory_limit {r['limit']}")
    if r["protocol"] == "change":
        parts.append(f"a change of {CHANGE:,}")
    if r["protocol"] == "batch":
        parts.append(f"batches of {r['batch']:,}")
    if r["protocol"] == "bench":
        parts.append("batches in the driver" if r["in_driver"] else "batches in a child")
    if r.get("again"):
        parts.append("run again")
    return ", ".join(parts)


def engine_side(small: dict, big: dict) -> str:
    """D-e: the engine's side, reported with no bar."""
    cells = [f"RSS peak {mb(small['rss_peak'])} → {mb(big['rss_peak'])} MB"]
    if small.get("duckdb") is not None:
        cells.append(f"DuckDB {mb(small['duckdb'])} → {mb(big['duckdb'])} MB")
    if "jvm_peak" in small:
        cells.append(f"JVM peak {mb(small['jvm_peak'])} → {mb(big['jvm_peak'])} MB")
    return "; ".join(cells)


def table(recs: list[dict]) -> tuple[list[str], list[tuple]]:
    """The gate's rows, and the keys of the rows within 5 % of their bar."""
    lines = ["| row | case | engine | small N | big N | small | big | bar | result |"]
    lines.append("|---|---|---|---|---|---|---|---|---|")
    near: list[tuple] = []
    a = [r for r in recs if r["protocol"] in ("A", "change")]
    keys = ("protocol", "pipeline", "engine", "source", "sink", "limit", "again")
    by = _pairs(a, lambda r: tuple(r.get(k) for k in keys))
    for key, (small, big, *_) in by.items():
        case, engine = case_name(small), small["engine"]
        if "failed" in small or "failed" in big:
            why = str(small.get("failed") or big.get("failed"))
            lines.append(line("D", case, engine, small, big, "", "", "", f"FAIL: {why}"))
            continue
        name = small["pipeline"]
        if "state_rows" in small and (name in S_PIPELINES or name == "join"):
            s, b = small["state_rows"] / small["rows"], big["state_rows"] / big["rows"]
            bar_, result = ("none", "reported") if name == "join" else ("≤ 1×", verdict(s, b, 1)[0])
            lines.append(line("S", case, engine, small, big, f"{s:.5f}", f"{b:.5f}", bar_, result))
        result, close = d_verdict(small["sverify"], big["sverify"])
        if close:
            near.append(key)
        cells = (f"{mb(small['sverify'])} MB", f"{mb(big['sverify'])} MB", f"≤ {GROWTH}×", result)
        lines.append(line("D", case, engine, small, big, *cells))
        held = [
            f"{k} {mb(small.get(k, 0))} → {mb(big.get(k, 0))} MB"
            for k in ("py_heap_peak", "arrow_peak", "read_peak", "tables")
        ]
        lines.append(line("D, by holder", case, engine, small, big, "; ".join(held), "", "", ""))
        lines.append(
            line(
                "D, engine",
                case,
                engine,
                small,
                big,
                engine_side(small, big),
                "",
                "none",
                "reported",
            )
        )
        secs = (f"{sum(small['seconds']):.1f} s", f"{sum(big['seconds']):.1f} s")
        lines.append(line("T", case, engine, small, big, *secs, "none", "reported"))
    b_recs = [r for r in recs if r["protocol"] == "B"]
    pairs = _pairs(b_recs, lambda r: (r["engine"], r["kind"], r["change"], r.get("again")))
    for (engine, kind, what, _again), (small, big, *_) in pairs.items():
        case = f"{kind}, {what}"
        if "failed" in small or "failed" in big:
            why = str(small.get("failed") or big.get("failed"))
            lines.append(line("C", case, engine, small, big, "", "", "", why))
            continue
        s, b = small["added_by_change_mb"], big["added_by_change_mb"]
        result, close = verdict(s, b, GROWTH)
        if close:
            near.append(("B", engine, kind, what))
        cells = (f"{s:,.0f} MB", f"{b:,.0f} MB", f"≤ {GROWTH}×", result)
        lines.append(line("C", case, engine, small, big, *cells))
        secs = (f"{small['change_refresh_s']:.2f} s", f"{big['change_refresh_s']:.2f} s")
        lines.append(line("T", case, engine, small, big, *secs, "none", "reported"))
    for r in recs:
        if r["protocol"] == "K":
            result = ("pass" if r["rc"] == 0 else "FAIL") + f": {r['summary']}"
            lines.append(f"| K | {r['test']} | {r['engine']} | | | | | all pass | {result} |")
    h = [r for r in recs if r["protocol"] in ("batch", "bench")]
    keys_h = ("protocol", "pipeline", "engine", "in_driver")
    for small, big, *_ in _pairs(h, lambda r: tuple(r.get(k) for k in keys_h)).values():
        case, engine = case_name(small), small["engine"]
        if "failed" in small or "failed" in big:
            why = str(small.get("failed") or big.get("failed"))
            lines.append(line("H", case, engine, small, big, "", "", "", why))
            continue
        refreshes = f"{len(small['seconds'])} → {len(big['seconds'])} refreshes"
        figures = [f"growth {mb(small['growth'])} → {mb(big['growth'])} MB"]
        if "sverify" in small:
            figures.insert(0, f"sverify {mb(small['sverify'])} → {mb(big['sverify'])} MB")
        figures.append(engine_side(small, big))
        lines.append(
            line("H", case, engine, small, big, refreshes, "; ".join(figures), "none", "reported")
        )
    return lines, near


def rerun(near: list[tuple], sizes: tuple[int, ...]) -> list[dict]:
    """The cases of the rows within 5 % of their bar, once more."""
    out = []
    for key in near:
        if key[0] == "B":
            _, engine, kind, what = key
            sizes_b = SIZES_B.get(engine, SIZES_B_SPARK)
            out += [
                _logged(change(engine, kind, n, what == "delete") | {"again": True})
                for n in sizes_b
            ]
            continue
        protocol, name, engine, source, sink, limit, _ = key
        spec = {"protocol": protocol, "pipeline": name, "engine": engine, "source": source}
        spec |= {k: v for k, v in (("sink", sink), ("limit", limit), ("again", True)) if v}
        out += [run(spec | {"rows": n, "batch": n // 4}) for n in sizes]
    return out


def main(argv: list[str]) -> None:
    argv, engines = bar.option(argv, "--engines")
    argv, only = bar.option(argv, "--only")
    argv, sizes_arg = bar.option(argv, "--sizes")
    argv, out = bar.option(argv, "--json")
    argv, given = bar.option(argv, "--from")
    engine_list = str(engines or ",".join(ENGINES)).split(",")
    parts = str(only or "A,B,K").split(",")
    sizes = tuple(int(float(s)) for s in sizes_arg.split(",")) if sizes_arg else SIZES_A
    if given:
        recs = [json.loads(line) for line in Path(given).read_text(encoding="utf-8").splitlines()]
    else:
        global OUT
        OUT = Path(out) if out else None
        if OUT is not None:
            OUT.write_text("", encoding="utf-8")
        recs = []
        if "A" in parts:
            recs += protocol_a(engine_list, sizes)
        if "B" in parts:
            recs += protocol_b(engine_list)
        if "K" in parts:
            recs += tests(engine_list)
        if "H" in parts:
            recs += split(engine_list, sizes)
    lines, near = table(recs)
    again = rerun(near, sizes) if near and not given else []
    print("\n".join(lines))
    if again:
        print("\nOnce more, the rows within 5 % of their bar:\n")
        print("\n".join(table(again)[0][2:]))


if __name__ == "__main__":
    main(sys.argv[1:])
