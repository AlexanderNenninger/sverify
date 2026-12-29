"""Nodes over tables with a column the query never names, over sinks that sverify 0.13.0
from PyPI wrote on Polars (ruling 648). `python -I nodes.py 0.13.0` with that release writes
`tables-0.13.0/` beside this file; tests/test_unread_columns_upgrade.py goes on from them.
sverify leaves a column out where no plan can hold its type; 0.13.0 kept some of them, and
a plan without the column has another digest."""

import json
import shutil
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource, from_query

DAY = datetime(2026, 11, 3)


def _struct(*fields: tuple[str, pa.DataType]) -> pa.DataType:
    return pa.struct(list(fields))


#: Each type of the unread column `c`, and a value of it.
KINDS: dict[str, tuple[pa.DataType, Any]] = {
    "struct64": (_struct(("x", pa.int64()), ("y", pa.string())), {"x": 1, "y": "a"}),
    "struct32": (_struct(("x", pa.int32()), ("y", pa.string())), {"x": 1, "y": "a"}),
    "list64": (pa.list_(_struct(("x", pa.int64()))), [{"x": 1}]),
    "list32": (pa.list_(_struct(("x", pa.int32()))), [{"x": 1}]),
    "mapstruct": (pa.map_(pa.string(), _struct(("x", pa.int64()))), [("a", {"x": 1})]),
    "map": (pa.map_(pa.string(), pa.int64()), [("a", 1)]),
    "binary": (pa.binary(), b"a"),
    "zoned": (pa.timestamp("us", "UTC"), DAY),
    "plain": (pa.int64(), 1),
}
STEPS: dict[str, Any] = {
    "ibis": lambda w: w.select("k"),
    "sql": sv.sql("SELECT k FROM w"),
    "filter": sv.sql("SELECT k FROM w WHERE k > 0"),
    "group": sv.sql("SELECT k, count(*) AS n FROM w GROUP BY k"),
}
#: A step that reads the column keeps it in the plan.
READS = "struct64-read"
NAMES = (*(f"{kind}-{step}" for kind in KINDS for step in STEPS), READS)
#: Nodes over a source that no longer gives its old rows.
FEEDS = ("feed-select", "feed-total", "feed-hourly")


def rows(kind: str, ks: list[int]) -> pa.Table:
    dtype, value = KINDS[kind]
    return pa.table({"k": pa.array(ks, pa.int64()), "c": pa.array([value] * len(ks), dtype)})


@sv.transform(requires={"w": [sv.arrives_within("ts", timedelta(hours=1))]})
def _hourly(w: Any) -> Any:
    return w.group_by(h=w.ts.truncate("h")).aggregate(n=w.count())


def _feed(root: Path) -> Any:
    """The rows whose `k` is in `feed.json`, half an hour apart."""

    def query(after: Any) -> pa.Table:
        ks = json.loads((root / "feed.json").read_text())
        ks = [k for k in ks if after is None or k > after]
        at = pa.array([DAY + timedelta(minutes=30 * k) for k in ks], pa.timestamp("us"))
        return rows("list64", ks).append_column("ts", at)

    return from_query(query, cursor_on="k", name="w")


def node(name: str, root: Path) -> Any:
    kind, step = name.split("-")
    if kind == "feed":
        steps = {
            "select": sv.sql("SELECT k FROM w"),
            "total": sv.sql("SELECT k // 4 AS g, count(*) AS n FROM w GROUP BY k // 4"),
            "hourly": _hourly,
        }
        made = _feed(root).pipe(steps[step])
    else:
        source = DeltaSource(str(root / f"{kind}_in"), name="w")
        made = source.pipe(STEPS.get(step, lambda w: w.select("k", x=w.c.x)))
    return made.write(DeltaSink(str(root / name)))


def sources(root: Path) -> None:
    for kind in KINDS:
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(root / f"{kind}_in", rows(kind, [1, 2]), configuration=feed)
    (root / "feed.json").write_text(json.dumps(list(range(1, 11))))


if __name__ == "__main__":
    from importlib.metadata import version

    release, engine = sys.argv[1], (*sys.argv[2:], "polars")[0]
    assert version("sverify") == release, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{release}"
    root = Path(f"/tmp/unread-{release}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    root.mkdir()
    sources(root)
    refused = []
    for name in (*NAMES, *FEEDS):
        try:
            node(name, root).refresh(engine=engine)
        except Exception as e:  # noqa: BLE001 - each engine refuses others
            refused.append(f"{name}: {type(e).__name__} {str(e)[:100]}")
    shutil.move(root, tables)
    sys.stdout.write("\n".join([f"wrote {tables}", *refused, ""]))
