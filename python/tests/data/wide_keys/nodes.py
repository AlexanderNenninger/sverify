"""Nodes grouped by a cast to BIGINT, over sinks that sverify 0.13.0 from PyPI wrote on DuckDB
and Polars (#6519, ruling 651). `python -I nodes.py 0.13.0` with that release writes
`tables-0.13.0/` beside this file; tests/test_wide_keys_upgrade.py goes on from them.
sverify computes such a key below the grouping; 0.13.0 left the cast out, so the plan has
another digest."""

import json
import shutil
import sys
import warnings
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource, from_query

ENGINES = ("duckdb", "polars")
DAY = datetime(2026, 11, 3)
_KEY = "SELECT CAST(a AS BIGINT) AS o"
#: Computed again once: a key cast to BIGINT, over a SMALLINT.
WIDE = {
    "count": f"{_KEY}, count(*) AS n FROM w GROUP BY 1",
    "sum": f"{_KEY}, sum(k) AS n FROM w GROUP BY 1",
    "max": f"{_KEY}, max(k) AS n FROM w GROUP BY 1",
    "beside": f"{_KEY}, a, count(*) AS n FROM w GROUP BY 1, 2",
    "none": f"{_KEY} FROM w GROUP BY 1",
    "where": f"{_KEY}, count(*) AS n FROM w WHERE k > 0 GROUP BY 1",
    "sets": f"{_KEY}, count(*) AS n FROM w GROUP BY GROUPING SETS ((1), ())",
}
#: The same plan as before.
SAME = {
    "plain": "SELECT a AS o, count(*) AS n FROM w GROUP BY a",
    "ungrouped": f"{_KEY} FROM w",
    "bigint": "SELECT CAST(k AS BIGINT) AS o, count(*) AS n FROM w GROUP BY 1",
    "integer": "SELECT CAST(a AS INTEGER) AS o, count(*) AS n FROM w GROUP BY 1",
    "smallint": "SELECT CAST(b AS SMALLINT) AS o, count(*) AS n FROM w GROUP BY 1",
    "expression": "SELECT k // 4 AS o, count(*) AS n FROM w GROUP BY 1",
}
#: Nodes over a source that no longer gives its old rows.
FEEDS = ("feed-none", "feed-count", "feed-hourly")


def rows(ks: list[int]) -> pa.Table:
    """Three keys and a NULL, and a key that only the row 2 has."""
    a = [9 if k == 2 else None if k % 4 == 0 else k % 4 for k in ks]
    ints = {"k": pa.int64(), "a": pa.int16(), "b": pa.int8()}
    return pa.table({c: pa.array(ks if c == "k" else a, t) for c, t in ints.items()})


@sv.transform(requires={"w": [sv.arrives_within("ts", timedelta(hours=1))]})
def _hourly(w: Any) -> Any:
    return w.group_by(h=w.ts.truncate("h"), o=w.a.cast("int64")).aggregate(n=w.count())


def _feed(root: Path) -> Any:
    """The rows whose `k` is in `feed.json`, half an hour apart."""

    def query(after: Any) -> pa.Table:
        ks = json.loads((root / "feed.json").read_text())
        ks = [k for k in ks if after is None or k > after]
        at = pa.array([DAY + timedelta(minutes=30 * k) for k in ks], pa.timestamp("us"))
        return rows(ks).append_column("ts", at)

    return from_query(query, cursor_on="k", name="w")


def node(name: str, root: Path, sink: Callable[[str], Any] | None = None) -> Any:
    """The node `name`, over the sources in `root`; its sink is a Delta table there, or the
    one that `sink` gives for the name."""
    kind, _, step = name.rpartition("-")
    source = _feed(root) if kind else DeltaSource(str(root / "in"), name="w")
    made = source.pipe(_hourly if step == "hourly" else sv.sql({**WIDE, **SAME}[step], name="w"))
    return made.write(sink(name) if sink else DeltaSink(str(root / name)))


def sources(root: Path) -> None:
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(root / "in", rows(list(range(1, 7))), configuration=feed)
    (root / "feed.json").write_text(json.dumps(list(range(1, 11))))


if __name__ == "__main__":
    from importlib.metadata import version

    release = sys.argv[1]
    assert version("sverify") == release, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{release}"
    root = Path(f"/tmp/wide-keys-{release}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    for engine in ENGINES:
        (root / engine).mkdir(parents=True)
        sources(root / engine)
        for name in (*WIDE, *SAME, *FEEDS):
            node(name, root / engine).refresh(engine=engine)
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
