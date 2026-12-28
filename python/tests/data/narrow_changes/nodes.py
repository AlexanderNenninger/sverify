"""Nodes that a narrow change of meaning touches, and others, over sinks that
sverify 0.12.0, 0.12.1 and 0.12.2 from PyPI wrote (ruling 544 R7). `python -I nodes.py 0.12.0`
with that release and deltalake writes `tables-0.12.0/` beside this file, and the same
with 0.12.1, which has #5538's fix without its entry, and with 0.12.2, which has the fixes
and entries of #5538, #5543, #5504, #5678 and #6056; tests/test_narrow_changes.py goes on
from them. On DuckDB, 0.12.0 added two float32 columns that a query casts to
float64 in single precision (#5538): 0.1 + 0.7 came out above 0.8. On DuckDB and
Spark, 0.12.0 and 0.12.1 stored the text '007' beside a NULL as the number 7 (#5504), and
all three do so beside a column of NULLs (#5630). On every engine, a refresh by the first
two rounded the sum of a decimal product (#5678). On DuckDB and Spark, they rounded the
sum of a double constant's column to an integer (#6056). `ratio` has a division that a cast
widens, whose written plan reads otherwise since #5552. `python -I nodes.py 0.12.1 filled width`
writes only these nodes, over the tables that are there, as `0.12.2 constant_sql` did."""

import shutil
import sys
import warnings
from datetime import datetime, timedelta
from decimal import Decimal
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


def sales(ids: Any) -> pa.Table:
    """Products with more decimal places than their factors: 0.37 * 0.15 = 0.0555."""
    ids = list(ids)
    price, rate = pa.array(["0.37"] * len(ids)), pa.array(["0.15"] * len(ids))
    return pa.table(
        {
            "i": pa.array([i % 2 for i in ids], pa.int64()),
            "p": price.cast(pa.decimal128(9, 2)),
            "r": rate.cast(pa.decimal128(4, 2)),
        }
    )


def total(t: Any) -> Any:
    return t.f.cast("float64") + t.g.cast("float64")


def plain(t: Any) -> Any:
    return t.select("i", "f")


def sums(t: Any) -> Any:
    return t.select("i", s=total(t))


def ratio(t: Any) -> Any:
    n = t.i.cast("int32")
    return t.select("i", q=(t.i * 3).cast("int32").cast("int64") // n)


def text(t: Any) -> Any:
    form = "CASE WHEN i = 1 THEN NULL ELSE '007' END"
    return sv.sql(f"SELECT i, {form} AS c, (SELECT max(i) FROM t) AS m FROM t", tables={"t": t})


def filled(t: Any) -> Any:
    return t.mutate(n=ibis.null()).select("i", c=_.n.fill_null("007"))


def width(t: Any) -> Any:
    return sv.sql("SELECT i, NULL::BIGINT AS b FROM t", tables={"t": t})


def constant(t: Any) -> Any:
    return t.mutate(z=ibis.literal(0.25)).aggregate(v=lambda s: s.z.sum())


def constant_sql(t: Any) -> Any:
    """The plan that both releases gave `constant`, whose constant is a decimal since #5616."""
    return sv.sql("SELECT sum(z) AS v FROM (SELECT *, 0.25::DOUBLE AS z FROM t) q", tables={"t": t})


def fees(t: Any) -> Any:
    return t.group_by("i").agg(fee=(t.p * t.r).sum())


def large(t: Any) -> Any:
    """Over the stored `fees`."""
    return t.filter(t.fee > Decimal("0.0825")).select("i", "fee")


BOUNDS = [_.f.between(0, 1), _.g.between(0, 1)]


@sv.transform(requires={"t": [sv.arrives_within("ts", timedelta(hours=3)), *BOUNDS]})
def hourly(t: Any) -> Any:
    return t.group_by(t.ts.truncate("h").name("h")).aggregate(s=total(t).max())


@sv.transform(requires={"t": [*BOUNDS, total(_) > 0.8]}, on_violation="quarantine")
def aside(t: Any) -> Any:
    return t.select("i")


RATIOS = range(1, 10)  # no division by zero
#: The nodes of #5678, by the table that each reads.
OF_SALES = {"fees": "sales", "large": "fees"}


def query(held: Any) -> Any:
    return from_query(
        lambda since: rows(i for i in held if since is None or i > since), cursor_on="i", name="t"
    )


def node(name: str, root: Path, held: Any = range(10), source: Any = None) -> Any:
    """`held` are the rows that the source of `query` and `ratio` returns, unless it is given."""
    if name in ("query", "ratio"):
        source = source or query(held)
    elif name in OF_SALES:
        source = DeltaSource(str(root / OF_SALES[name]), name="t")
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
        "constant": sv.transform()(constant),
        "constant_sql": sv.transform()(constant_sql),
        "sums": sv.transform(requires={"t": BOUNDS})(sums),
        "query": sv.transform(requires={"t": BOUNDS})(sums),
        "ratio": sv.transform(requires={"t": [_.i.between(1, 100)]})(ratio),
        "fees": sv.transform()(fees),
        "large": sv.transform()(large),
        "hourly": hourly,
        "aside": aside,
    }[name]
    return source.pipe(made).write(DeltaSink(str(root / name)))


NAMES = ("plain", "where", "text", "constant", "sums", "query", "ratio", "hourly", "aside")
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
    write_deltalake(root / "sales", sales(range(3)), configuration=feed)
    for name in (*NAMES, *NULLS, *OF_SALES):
        node(name, root, RATIOS if name == "ratio" else range(10)).refresh(engine="duckdb")
    DeltaTable(root / "expired").delete("i < 2")  # hour 0, which is final
    node("hourly", root).refresh(engine="duckdb")
    write_deltalake(root / "sales", sales(range(3, 6)), mode="append")
    for name in OF_SALES:  # the refresh that rounds
        node(name, root).refresh(engine="duckdb")
    shutil.move(root, tables)
    sys.stdout.write(f"wrote {tables}\n")
