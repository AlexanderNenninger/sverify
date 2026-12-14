"""What a pipeline holds of an Arrow-fed input between refreshes (#1329, A1).

One row per source kind, for one engine, in a fresh process: the bytes held
by the source object, by the connection (as an Arrow table) and by the store
(the sealed copy's Arrow size), and the driver's peak resident memory after
the first load and after a small change (`ru_maxrss`).

    python -m sverify_dev.input_held ENGINE KIND ROWS [delete] [profile] [read]

The change inserts `CHANGE` rows, or with `delete` deletes `CHANGE` rows the
input holds (every kind but `append`, whose source only appends). With
`read`, on Polars, an aggregate over the input's table as the pipeline binds
it after the change, with its time and the peak it adds (ruling 459, T8).

`KIND` is `delta` (files the engine reads itself), `direct` (a source that
makes its rows per call and holds no table), `append` (`sverify.io.Source`
with append batches) or `static` (`StaticSource`). The same script runs on
main, where nothing is sealed (`Pipeline.inputs` is missing), for the
numbers before.
"""

from __future__ import annotations

import gc
import json
import os
import resource
import sys
import tempfile
import threading
import time

import numpy as np
import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify._store import store_for
from sverify.incremental import Snapshot, SourceBatch
from sverify.io import Batch, DeltaSource, Source, StaticSource

CHANGE = 1_000


def rows(lo: int, hi: int) -> pa.Table:
    """The rows with ids `lo..hi`, each a function of its id alone, so that
    any range is made without the rows before it (#4125)."""
    ids = np.arange(lo, hi, dtype=np.int64)
    mixed = ids.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)  # wraps: a hash
    return pa.table(
        {
            "id": ids,
            "cust": (mixed % np.uint64(1000)).astype(np.int64),
            "amount": (mixed >> np.uint64(11)).astype(np.float64) / 2.0**53 + 1,
            "qty": (ids % 8 + 1).astype(np.int64),
        }
    )


def inserted(n: int) -> pa.Table:
    """The change's rows, for an input of `n` rows: the next `CHANGE` ids."""
    return rows(n, n + CHANGE)


def deleted(n: int) -> pa.Table:
    """The rows a delete removes from an input of `n` rows: its first
    `CHANGE`, made alone. Slicing them from the whole input built it in the
    driver, which was most of the delete's measured peak (#4125)."""
    return rows(0, min(n, CHANGE))


class Direct:
    """The rows `0..n` of `rows`, made on each call: no table held."""

    name = "t"

    def __init__(self, n: int, delete: bool = False):
        self.n, self.v, self.delete = n, 0, delete

    def schema(self) -> pa.Schema:
        return rows(0, 0).schema

    def latest(self) -> int:
        return self.v

    def snapshot(self, version: int | None = None) -> Snapshot:
        v = self.v if version is None else version
        table = rows(0, self.n)
        if v and self.delete:
            table = table.slice(CHANGE)
        elif v:
            table = pa.concat_tables([table, inserted(self.n)])
        return Snapshot(version=v, table=table, facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.v if until is None else until
        if end == since:
            return SourceBatch.unchanged(since)
        if self.delete:
            return SourceBatch.from_changes(since, end, deletes=deleted(self.n), assumes="Δ")
        return SourceBatch.from_changes(since, end, inserts=inserted(self.n), assumes="Δ")


class Appended(Source):
    def __init__(self, n: int):
        super().__init__("t", assumes="ids only grow")
        self.n, self.last = n, None

    def read(self, since):
        if since is None:
            return Batch(table=rows(0, self.n), cursor=self.n)
        if self.last == since:
            return None
        return Batch(table=rows(since, since + CHANGE), cursor=since + CHANGE)


@sv.transform()
def per_cust(t):
    return t.group_by("cust").aggregate(n=t.id.count(), qty=t.qty.sum())


def nbytes(x: object) -> int:
    return x.nbytes if isinstance(x, pa.Table) else 0


def source_held(src: object) -> int:
    held = sum(nbytes(v) for v in vars(src).values())
    state = getattr(src, "_state", None)
    if state is not None:
        held += nbytes(state.table) + sum(
            nbytes(getattr(e, "change", None)) for e in getattr(state.log, "_entries", [])
        )
    return held + nbytes(getattr(src, "table", None))


def store_held(pipe: object) -> int:
    held = 0
    for state, _ in getattr(pipe, "inputs", {}).values():
        held += nbytes(state.to_arrow() if hasattr(state, "to_arrow") else state)
    return held


def peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (2**20 if sys.platform == "darwin" else 2**10)


def rss_mb() -> float:
    with open("/proc/self/statm", encoding="utf-8") as f:
        return int(f.read().split()[1]) * 4096 / 2**20


class Sampler:
    """The resident memory of the process, sampled from a thread (Linux):
    where the main thread was each time it passed a new high above `floor`."""

    def __init__(self) -> None:
        self.floor = 0.0
        self.high = 0.0
        self.steps: list[tuple[float, str]] = []
        self.on = True
        self.main = threading.main_thread().ident or 0
        threading.Thread(target=self._run, daemon=True).start()

    def start(self) -> None:
        self.floor = self.high = rss_mb()

    def _run(self) -> None:
        while self.on:
            now = rss_mb()
            if now > self.high and self.floor:
                self.high = now
                frame = sys._current_frames().get(self.main)
                names = []
                while frame is not None and len(names) < 40:
                    code = frame.f_code
                    if "sverify" in code.co_filename or "polars" in code.co_filename:
                        base = os.path.basename(code.co_filename)
                        names.append(f"{base}:{code.co_name}:{frame.f_lineno}")
                    frame = frame.f_back
                self.steps.append((now, " < ".join(names[:7])))
            time.sleep(0.002)


def profiled(owner: object, name: str, label: str, sampler: Sampler, out: list) -> None:
    """Wrap `owner.name` so that each call records what it adds to the
    process's resident memory above its start, and its wall time."""
    inner = getattr(owner, name)

    def call(*args, **kwargs):
        start, t0 = rss_mb(), time.perf_counter()
        who = ">".join(sys._getframe(i).f_code.co_name for i in (1, 2, 3))
        rows = [getattr(a, "num_rows", None) for a in args if hasattr(a, "num_rows")]
        try:
            return inner(*args, **kwargs)
        finally:
            out.append(
                (f"{label} rows={rows} from {who}", sampler.high - start, time.perf_counter() - t0)
            )

    setattr(owner, name, call)


def profile_calls(engine: str, out: list, sampler: Sampler) -> None:
    from sverify import _state, incremental

    profiled(_state.Merger, "__call__", "Merger.__call__", sampler, out)
    profiled(incremental, "put_table", "put_table", sampler, out)
    profiled(incremental, "matching", "matching", sampler, out)
    profiled(incremental, "arrow_of", "arrow_of", sampler, out)
    view = incremental.IncrementalView
    for m in ("_delta", "_linear_change", "_touched_change", "_semi_change", "_diff"):
        profiled(view, m, f"IncrementalView.{m}", sampler, out)
    for store in {type(store_for(engine))}:
        for m in ("expanded", "kept", "has_negative", "merge", "negated", "apply"):
            profiled(store, m, f"{store.__name__}.{m}", sampler, out)


def read_bound(held: object) -> tuple[float, float]:
    """The seconds and the peak an aggregate over the bound table `held`
    (a store's state, read through its frame) adds, on Polars."""
    import polars as pl

    before, started = peak_mb(), time.perf_counter()
    frame = held.view()  # type: ignore[attr-defined]
    frame.select(pl.len(), pl.col("qty").sum()).collect(engine="streaming")
    return time.perf_counter() - started, peak_mb() - before


def main(
    engine: str,
    kind: str,
    n: int,
    profile: bool = False,
    delete: bool = False,
    read: bool = False,
) -> dict:
    if delete and kind == "append":
        raise ValueError("an append source only appends: no delete")
    path = ""
    if kind == "delta":
        path = tempfile.mkdtemp() + "/t"
        write_deltalake(path, rows(0, n), configuration={"delta.enableChangeDataFeed": "true"})
        src = DeltaSource(path)
    elif kind == "direct":
        src = Direct(n, delete)
    elif kind == "append":
        src = Appended(n)
    else:
        src = StaticSource(rows(0, n), name="t")
    node = per_cust(src)
    node.refresh(engine=engine)
    gc.collect()
    first = peak_mb()
    if kind == "delta" and delete:
        from deltalake import DeltaTable

        DeltaTable(path).delete(f"id < {CHANGE}")
    elif kind == "delta":
        write_deltalake(path, inserted(n), mode="append")
    elif kind == "direct":
        assert isinstance(src, Direct)
        src.v = 1
    elif kind == "static":
        assert isinstance(src, StaticSource)
        change = sv.io.Changes(deletes=deleted(n)) if delete else sv.io.Changes(inserts=inserted(n))
        src.apply(change)
    calls: list = []
    started = time.perf_counter()
    sampler = Sampler() if profile else None
    base = 0.0
    if sampler is not None:
        profile_calls(engine, calls, sampler)
        sampler.start()
        base = rss_mb()
    node.refresh(engine=engine)
    seconds = time.perf_counter() - started
    gc.collect()
    peak = peak_mb()  # before the measurement below reads the state
    if sampler is not None:
        for label, added, secs in calls:
            if added > 5:
                print(f"PROFILE {engine} {kind} {label} +{added:.0f} MB {secs:.2f}s")
        print(f"PROFILE {engine} {kind} refresh high +{sampler.high - base:.0f} MB over {base:.0f}")
        last = 0.0
        for rss, where in sampler.steps:
            if rss - last >= 40:
                print(f"PROFILE {engine} {kind} reached {rss:.0f} MB in {where}")
                last = rss
    pipe = node._stage.pipe
    held = pipe.con.get("t")
    read_s = read_mb = None
    if read and engine == "polars" and hasattr(held, "view"):
        read_s, read_mb = read_bound(held)
    out = {
        "protocol": "B",
        "engine": engine,
        "kind": kind,
        "change": "delete" if delete else "insert",
        "rows": n,
        "source_mb": source_held(src) / 2**20,
        "connection_mb": nbytes(held) / 2**20,
        "connection_is": type(held).__name__,
        "store_mb": store_held(pipe) / 2**20,
        "peak_after_first_mb": first,
        "peak_after_change_mb": peak,
        "added_by_change_mb": peak - first,
        "change_refresh_s": seconds,
        "read_s": read_s,
        "read_added_mb": read_mb,
    }
    print(json.dumps(out))
    return out


if __name__ == "__main__":
    main(
        sys.argv[1],
        sys.argv[2],
        int(sys.argv[3]),
        profile="profile" in sys.argv[4:],
        delete="delete" in sys.argv[4:],
        read="read" in sys.argv[4:],
    )
