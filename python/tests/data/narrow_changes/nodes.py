"""Nodes that a narrow change of meaning touches, and others, over sinks that
sverify 0.12.0 and 0.12.1 from PyPI wrote (ruling 544 R7). `python -I nodes.py 0.12.0`
with that release and deltalake writes `tables-0.12.0/` beside this file, and the same
with 0.12.1, which has #5538's fix without its entry; tests/test_narrow_changes.py
goes on from them. On DuckDB, 0.12.0 added two float32 columns that a query casts to
float64 in single precision (#5538): 0.1 + 0.7 came out above 0.8. On DuckDB and
Spark, both releases stored the text '007' beside a NULL as the number 7 (#5504), also
beside a column of NULLs (#5630). `python -I nodes.py
0.12.1 filled width` writes only these nodes, over the tables that are there."""

import shutil
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from sverify.io import DeltaSink, DeltaSource, from_query

DAY = datetime(2026, 11, 3)


def rows(ids: Any) -> pa.Table:
    ids = list(ids)
    return pa.table(
        {
            "i": pa.array(ids, pa.int64()),
            "f": pa.array([0.5 if i % 2 else 0.1 for i in ids], pa.float32()),
            "g": pa.array([0.3 if i % 2 else 0.7 for i in ids], pa.float32()),
            "ts": pa.array([DAY + timedelta(minutes=30 * i) for i in ids], pa.timestamp("us")),
        }
    )


def total(t: Any) -> Any:
    return t.f.cast("float64") + t.g.cast("float64")


def plain(t: Any) -> Any:
    return t.select("i", "f")


def sums(t: Any) -> Any:
    return t.select("i", s=total(t))


def text(t: Any) -> Any:
    form = "CASE WHEN i = 1 THEN NULL ELSE '007' END"
    return sv.sql(f"SELECT i, {form} AS c, (SELECT max(i) FROM t) AS m FROM t", tables={"t": t})


def filled(t: Any) -> Any:
    return t.mutate(n=ibis.null()).select("i", c=_.n.fill_null("007"))


def width(t: Any) -> Any:
    return sv.sql("SELECT i, NULL::BIGINT AS b FROM t", tables={"t": t})


BOUNDS = [_.f.between(0, 1), _.g.between(0, 1)]


@sv.transform(requires={"t": [sv.arrives_within("ts", timedelta(hours=3)), *BOUNDS]})
def hourly(t: Any) -> Any:
    return t.group_by(t.ts.truncate("h").name("h")).aggregate(s=total(t).max())


@sv.transform(requires={"t": [*BOUNDS, total(_) > 0.8]}, on_violation="quarantine")
def aside(t: Any) -> Any:
    return t.select("i")


def query(held: Any) -> Any:
    return from_query(
        lambda since: rows(i for i in held if since is None or i > since), cursor_on="i", name="t"
    )


def node(name: str, root: Path, held: Any = range(10), source: Any = None) -> Any:
    """`held` are the rows that the source of `query` returns, unless it is given."""
    if name == "query":
        source = source or query(held)
    else:
        where = "f::DOUBLE + g::DOUBLE > 0.8" if name == "where" else None
        source = DeltaSource(
            str(root / ("expired" if name == "hourly" else "in")), name="t", where=where
        )
    made = {
        "plain": sv.transform()(plain),
        "where": sv.transform()(plain),
        "text": sv.transform()(text),
        "filled": sv.transform()(filled),
        "width": sv.transform()(width),
        "sums": sv.transform(requires={"t": BOUNDS})(sums),
        "query": sv.transform(requires={"t": BOUNDS})(sums),
        "hourly": hourly,
        "aside": aside,
    }[name]
    return source.pipe(made).write(DeltaSink(str(root / name)))


NAMES = ("plain", "where", "text", "sums", "query", "hourly", "aside")
NULLS = ("filled", "width")

if __name__ == "__main__":
    from importlib.metadata import version

    release = sys.argv[1]
    assert version("sverify") == release, version("sverify")
    warnings.filterwarnings("ignore")
    tables = Path(__file__).parent / f"tables-{release}"
    root = Path(f"/tmp/narrow-{release}")  # Delta records where a table was made
    shutil.rmtree(root, ignore_errors=True)
    if only := sys.argv[2:]:
        shutil.copytree(tables, root)
        for name in only:
            node(name, root).refresh(engine="duckdb")
            shutil.copytree(root / name, tables / name)
        sys.exit()
    shutil.rmtree(tables, ignore_errors=True)
    feed = {"delta.enableChangeDataFeed": "true"}
    for name in ("in", "expired"):
        write_deltalake(root / name, rows(range(10)), configuration=feed)
    for name in (*NAMES, *NULLS):
        node(name, root).refresh(engine="duckdb")
    DeltaTable(root / "expired").delete("i < 2")  # hour 0, which is final
    node("hourly", root).refresh(engine="duckdb")
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
