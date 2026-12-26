"""Nodes with a column named like one of sverify's own, which neither the plan nor the
record shows, over sinks that sverify 0.12.1 from PyPI wrote (ruling 544, amendment A).
`python -I nodes.py 0.12.1` with that release and deltalake writes `tables-0.12.1/` beside
this file; tests/test_internal_names.py goes on from them. A step between the table and the
output names a time `__hi`: 0.12.1 lost the hour, or the window's rows, that a batch touched
(#5807). A table is partitioned by a column `FILE`, or by `file` under a column
mapping: DuckDB read it as the data file's path, or as NULL (#5801). A step above a semi
join names a constant `__weight`: a new row got 1 for it (#5870)."""

import shutil
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource

DAY = datetime(2026, 11, 3)
#: Each node's name for the time, its partition column, or its name for a constant 7. The
#: nodes `*_right` are right.
TIMES = {"hour": "__hi", "frame": "__hi", "hour_right": "at", "frame_right": "at"}
PARTS = {"path": "FILE", "mapped": "file", "parts_right": "k"}
SEVENS = {"weight": "__weight", "weight_right": "seven"}
NAMES = (*TIMES, *PARTS, *SEVENS)


def rows(ids: Any) -> pa.Table:
    ids = list(ids)
    at = [DAY + timedelta(minutes=20 * i) for i in ids]
    return pa.table({"i": pa.array(ids, pa.int64()), "ts": pa.array(at, pa.timestamp("us"))})


def parts(name: str) -> pa.Table:
    return pa.table({"i": [1, 2], PARTS[name]: ["x", "y"]})


def _hour(t: Any, at: str) -> Any:
    named = t.select("i", **{at: t.ts})
    return named.group_by(h=named[at].truncate("h")).aggregate(n=named.i.nunique())


def _frame(t: Any, at: str) -> Any:
    named = t.select("i", "ts", **{at: t.ts - ibis.interval(hours=1)})
    near = ibis.window(order_by=named.ts, range=(-ibis.interval(minutes=30), 0))
    return named.select("i", "ts", before=named[at], high=named.i.max().over(near))


def _sevens(t: Any, keys: Any, seven: str) -> Any:
    held = t.semi_join(keys, t.i == keys.i).mutate(**{seven: ibis.literal(7)})
    return held.filter(held[seven] > 0).select("i", amount=held[seven])


def node(name: str, root: Path) -> Any:
    source = DeltaSource(str(root / (name + "_in" if name in PARTS else "in")), name="t")

    if name in SEVENS:
        keys = DeltaSource(str(root / "keys_in"), name="keys")
        kept = sv.transform()(lambda t, keys: _sevens(t, keys, SEVENS[name]))
        return kept(source, keys).write(DeltaSink(str(root / name)))

    @sv.transform()
    def made(t: Any) -> Any:
        if name in PARTS:
            return t.select("i", k=t[PARTS[name]])
        return (_hour if name.startswith("hour") else _frame)(t, TIMES[name])

    return source.pipe(made).write(DeltaSink(str(root / name)))


if __name__ == "__main__":
    from importlib.metadata import version

    release = sys.argv[1]
    assert version("sverify") == release, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{release}"
    root = Path(f"/tmp/names-{release}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(root / "in", rows([0, 1, 3, 4]), configuration=feed)
    write_deltalake(root / "keys_in", pa.table({"i": range(5)}), configuration=feed)
    for name, column in PARTS.items():
        mapping = {"delta.columnMapping.mode": "name"} if name == "mapped" else {}
        write_deltalake(
            root / f"{name}_in", parts(name), partition_by=[column], configuration=mapping
        )
    for name in NAMES:
        node(name, root).refresh(engine="duckdb")
    write_deltalake(root / "in", rows([2]), mode="append")
    for name in (*TIMES, *SEVENS):
        node(name, root).refresh(engine="duckdb")
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
