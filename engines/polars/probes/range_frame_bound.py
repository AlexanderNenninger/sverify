"""Polars 2.2.0: a RANGE frame's bound past the end of its key's type (#5721), in memory
and streaming. For each integer width, keys at both ends of the type: the native `k - 1`
and `k + 1`, then `count(*) OVER (ORDER BY k RANGE ...)` as sverify runs it, whose bound is
a 128-bit `search_sorted`: the plan without the guard, and with it. The optimizer flags are
sverify's own (`_OPTIMIZATIONS`): a pushed predicate skips a guard."""

import json

import ibis
import polars as pl
import pyarrow as pa

from sverify.engine import written_plan
from sverify.ibis_substrait import relations, to_substrait
from sverify_polars.engine import _OPTIMIZATIONS, raising_issues, to_lazy

print("polars", pl.__version__)
guard = relations.frame_guard


def outcome(lf: pl.LazyFrame, engine: str) -> object:
    try:
        with raising_issues():
            return lf.collect(engine=engine, optimizations=_OPTIMIZATIONS).rows()
    except Exception as e:  # noqa: BLE001 - the outcome is what is recorded
        return f"{type(e).__name__}: {e}"


for bits in (8, 16, 32, 64):
    lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    ty = getattr(pa, f"int{bits}")()
    r = ibis.table({"k": f"int{bits}"}, name="r")
    for keys, frame in (([lo, 0, None], (1, 0)), ([hi, 0, None], (0, 1)), ([lo + 1, 0], (1, 0))):
        w = ibis.range_window(order_by="k", preceding=frame[0], following=frame[1])
        query = r.select("k", n=r.count().over(w))
        relations.frame_guard = lambda *_: None
        bare = json.loads(written_plan(json.dumps(to_substrait(query))))
        relations.frame_guard = guard
        plan = json.loads(written_plan(json.dumps(to_substrait(query))))
        table = pa.table({"k": pa.array(keys, ty)})
        native = pl.from_arrow(table).lazy().select(pl.col("k") - frame[0] + frame[1])
        frames = {
            "native": native,
            "no guard": to_lazy(bare, {"r": table}),
            "guard": to_lazy(plan, {"r": table}),
        }
        for name, lf in frames.items():
            memory, streaming = (outcome(lf, e) for e in ("in-memory", "streaming"))
            same = "same" if memory == streaming else f"streaming: {streaming}"
            print(f"int{bits} {keys} {frame} {name}: {memory} ({same})")
