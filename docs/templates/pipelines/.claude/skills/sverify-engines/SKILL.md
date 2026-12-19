---
name: sverify-engines
description: >
  Run sverify-checked transforms on DuckDB, Polars or Spark, or
  write their plans as DuckDB, Snowflake or Spark SQL with the same
  semantics. Use when a user wants the same result on several engines, moves
  a job between engines or to a warehouse, gets
  `sverify.engines.UnsupportedError` and wants to know why, or aligns two time series with `asof_join`.
---

# sverify engines: one plan, the same answer everywhere

The same SQL text means different things on different engines: integer `/`
truncates in PostgreSQL but gives a double in DuckDB and Spark; NULLs sort
first or last depending on the engine; ties in a sort or window break
differently. sverify translates the plan Lean checked for each engine with
every such choice spelled out, or refuses it where an engine can't match.

## Pick the engine when you refresh

A node runs the plan Lean checked; the engine is chosen at refresh time, and
the rows are the same on each:

```python
import json

import ibis
import pyarrow as pa

import sverify as sv
from sverify.engines import ENGINES
from sverify.io import StaticSource

orders = StaticSource(pa.table({"id": [1, 2, 3], "amount": [7, -7, None]}), name="orders")


@sv.transform()
def halves(orders):
    return orders.select(orders.id, half=orders.amount // 2)


results = {}
for engine in ENGINES:  # "duckdb", and with its extra "polars"
    node = halves(orders)
    node.refresh(engine=engine)
    # A node's rows come in no particular order: compare them as bags.
    results[engine] = sorted(map(repr, node.to_arrow().to_pylist()))
print(sorted(results))
# ['duckdb', 'polars']
assert len({repr(r) for r in results.values()}) == 1  # the same rows everywhere
```

`refresh(engine="spark")` or a Spark session runs on Spark (the `spark`
extra, Java 17 or 21). `node.to_polars()` and `node.to_pandas()` return the
rows in those libraries.

## Write the plan as warehouse SQL

`node.to_sql(dialect)` writes the node's plan as SQL whose meaning is the
model's, and refuses a plan whose contract is not proved; `report.to_sql`
does the same for a report (`report.to_substrait()` is the portable plan):

```python
for dialect in ("duckdb", "snowflake", "spark"):
    assert node.to_sql(dialect).startswith("SELECT")
```

`sverify.engines.run(con, node.internal_plan, engine)` runs the plan over a
connection's tables; `engine="spark"` or a Spark session configured with
`SPARK_CONF` runs it on Spark. `sverify.engines.plan.to_sql(plan, dialect)` writes
any plan in sverify's internal form, and is outside the 1.x promise.

## Why a plan is refused

`to_sql` and the engines raise `UnsupportedError`, with the reason, wherever
their answer would differ from the model's:

```python
@sv.transform()
def numbered(orders):
    w = ibis.window(group_by="id", order_by="amount")
    return orders.mutate(rn=ibis.row_number().over(w))


print(numbered(orders).to_sql("snowflake")[:6])  # ties are open: the report is not deterministic
# SELECT
```

* Snowflake and Spark tables have no row order. Under the default
  lenses (`rows="multiset"`) the SQL leaves ties and the rows of a
  `LIMIT` open, as the portable semantics does, and writes no ordinal: a plan's last
  sort orders its result, and the report's `deterministic` says whether a
  rerun can return other rows. Lenses with `rows="sequence"` ask for
  the model's list order, which these engines refuse. `SUM` or `AVG` of
  doubles is Spark's own, within the plan's bound of the portable profile's sum.
* Snowflake has no interval type: interval-valued expressions are refused.
* The warehouse setup the SQL assumes: Snowflake time columns are
  `TIMESTAMP_NTZ`, strings have no collation, names are quoted lower case;
  Spark sessions use `sverify_spark.dialect.SPARK_CONF` (ANSI mode, a pinned time
  zone, NTZ timestamps) and the `UTF8_BINARY` collation.

## Align two time series: `asof_join`

`sv.asof_join(left, right, on="ts", by="device", tolerance=...)` matches each
left row with the latest right row at or before it, at most `tolerance`
earlier, built from a range join and `ROW_NUMBER` that Lean checks like any
plan. Each engine runs the join in one sorted pass: DuckDB as its `ASOF JOIN`, Polars as
`join_asof`, Spark as a union of both sides and one window. Its cost is a sort of each side. On Polars and Spark a join with a
`tolerance` runs under a bound on the `on` column, stated in `requires`. An engine refuses a join on
a column type its as-of join is not probed on, such as a time of day or a list. Cast the
column, or run on another engine. Without a key on `(by, on)` on the right side, two right rows may tie
for "latest": the guarantees hold for either pick, and the result is not
deterministic. With keys on both sides it is:

```python
from datetime import datetime

from ibis import _

acc = ibis.table({"device": "!int64", "ts": "!timestamp", "ax": "float64"}, name="acc")
gyr = ibis.table({"device": "!int64", "ts": "!timestamp", "gx": "float64"}, name="gyr")


@sv.transform(
    requires={
        "acc": [sv.unique("device", "ts"), _.ts >= datetime(2000, 1, 1)],
        "gyr": [sv.unique("device", "ts")],
    },
    ensures=[_.ts_right.isnull() | (_.ts_right <= _.ts)],
)
def aligned(acc, gyr):
    return sv.asof_join(acc, gyr, on="ts", by="device", tolerance=ibis.interval(milliseconds=10))


aligned(acc, gyr)  # on Ibis tables: checks the contract, returns an expression
assert aligned.report.verdict == sv.Verdict.PROVED
```

## More

[references/semantics.md](references/semantics.md): how each engine is made
to agree with the model (NULLs, integers, doubles, strings, time).
