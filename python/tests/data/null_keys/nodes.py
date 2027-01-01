"""Nodes with a `NULL` whose type only the plan states, over sinks that sverify 0.13.0 from PyPI
wrote on DuckDB and Polars (#6709, #6733). `python -I nodes.py 0.13.0` with that release writes
`tables-0.13.0/` beside this file; tests/test_null_keys_upgrade.py goes on from them.
sverify gives such a key or argument a column below the grouping; 0.13.0 left it in place, so the
plan has another digest."""

import json
import shutil
import sys
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify.io import DeltaSink, DeltaSource, from_query

ENGINES = ("duckdb", "polars")
_CASE = "CASE WHEN k > 1 THEN ([NULL, 70000::INTEGER])[2] ELSE (NULL::INTEGER[])[1] END"
#: Computed again once: a grouping key whose type the parser holds open (#6709, ruling 675).
#: 0.13.0 refused an aggregate's argument of this kind, but a count's, which is in `SAME`.
MOVED = {
    "date": "SELECT NULL::DATE AS o, count(*) AS n FROM w GROUP BY 1",
    "beside": "SELECT NULL::DOUBLE AS o, a, sum(k) AS n FROM w GROUP BY 1, 2",
    "none": "SELECT NULL::BIGINT AS o FROM w GROUP BY 1",
    "untyped-key": "SELECT NULL AS o, count(*) AS n FROM w GROUP BY 1",
    "case-key": "SELECT CASE WHEN k > 1 THEN NULL::DATE END AS o, count(*) AS n FROM w GROUP BY 1",
    "element-key": "SELECT (NULL::BIGINT[])[1] AS o, count(*) AS n FROM w GROUP BY 1",
}
#: Computed again once: the plan now states the type of what a list of `NULL`s holds (#6591).
READ = {
    "element": "SELECT k, (NULL::DATE[])[1] AS o FROM w",
    "element-bigint": "SELECT k, (NULL::BIGINT[])[1] AS o FROM w",
    # An int64 in 0.13.0's sink, as now (#6733).
    "case": f"SELECT k, {_CASE} AS o FROM w",
}
#: The same plan as before.
SAME = {
    "plain": "SELECT a AS o, count(*) AS n FROM w GROUP BY a",
    "ungrouped": "SELECT k, NULL::DATE AS o FROM w",
    "ungrouped-untyped": "SELECT k, NULL AS o FROM w",
    "count": "SELECT a AS o, count(NULL::DATE) AS n FROM w GROUP BY a",
    "count-untyped": "SELECT a AS o, count(NULL) AS n FROM w GROUP BY a",
}
#: A column whose type in a new sink #6591 changed (#6733).
RETYPED = {"untyped": "SELECT k, ([NULL, NULL])[1] AS o FROM w"}
QUERIES = {**MOVED, **READ, **SAME, **RETYPED}
#: 0.13.0 stored the int64 7 (#6760, #6775).
WRONG = {
    name: f"SELECT k, coalesce(x[1], '007') AS o FROM (SELECT k, {x} AS x FROM w)"
    for name, x in {
        "text": "[NULL::VARCHAR]",
        "prepend": "list_prepend(NULL::VARCHAR, NULL::VARCHAR[])",
        "concat": "list_concat([NULL::VARCHAR], NULL::VARCHAR[])",
        "flatten": "flatten([[NULL::VARCHAR]])",
    }.items()
}
#: A node over a source that no longer gives its old rows.
FEEDS = ("feed-date", "feed-untyped-key", "feed-element")


def rows(ks: list[int]) -> pa.Table:
    return pa.table({"k": pa.array(ks, pa.int64()), "a": pa.array([k % 3 for k in ks], pa.int64())})


def _feed(root: Path) -> Any:
    """The rows whose `k` is in `feed.json`."""

    def query(after: Any) -> pa.Table:
        ks = json.loads((root / "feed.json").read_text())
        return rows([k for k in ks if after is None or k > after])

    return from_query(query, cursor_on="k", name="w")


def node(name: str, root: Path, sink: Callable[[str], Any] | None = None) -> Any:
    """The node `name`, over the sources in `root`; its sink is a Delta table there, or the
    one that `sink` gives for the name."""
    feed, step = name.startswith("feed-"), name.removeprefix("feed-")
    source = _feed(root) if feed else DeltaSource(str(root / "in"), name="w")
    made = source.pipe(sv.sql({**QUERIES, **WRONG}[step], name="w"))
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
    root = Path(f"/tmp/null-keys-{release}")  # Delta records where a table was made
    for old in (root, tables):
        shutil.rmtree(old, ignore_errors=True)
    for engine in ENGINES:
        (root / engine).mkdir(parents=True)
        sources(root / engine)
        for name in (*QUERIES, *FEEDS, *WRONG):
            try:
                node(name, root / engine).refresh(engine=engine)
            except (sv.errors.SverifyError, ValueError) as e:  # no table of 0.13.0, no test
                shutil.rmtree(root / engine / name, ignore_errors=True)
                sys.stdout.write(f"{engine} {name}: {type(e).__name__} {str(e)[:120]}\n")
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
