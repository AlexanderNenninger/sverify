# Nodes and composing contracts

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

The examples on this page run in order (`python/tests/test_readme.py`), from this setup:

``` python
import os

import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
from sverify.io import DeltaSink, DeltaSource
```


# Composing contracts

When one contracted transformation's result feeds another, sverify proves the downstream precondition from the upstream contract, with no check on the data:

``` python
@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
              ensures=[_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull(), sv.unique("id")])
def paid(orders):
    return orders.filter(orders.amount.notnull())

@sv.transform(requires={"t": [_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull()]},
              ensures=[_.doubled >= 0, _.doubled.notnull()])
def doubled_paid(t):
    return t.select(t.id, t.customer, doubled=t.amount * 2)

expr = doubled_paid(paid(orders))
print(doubled_paid.report)
# proved
# The output guarantees:
#   doubled ≥ 0
#   doubled is never NULL
# Each run checks on the data:
#   t: amount ≥ 0          ← what `paid` guarantees, named by `t`, the parameter
#   t: amount is never NULL
#   t: no two rows share id
```

If the upstream contract doesn't imply the downstream precondition, the call fails at once with a [CompositionError](../reference/errors.CompositionError.md#sverify.errors.CompositionError) (in `sverify.errors`) that names the broken link. A downstream contract reads each DATE and TIMESTAMP column as lying in the portable profile's calendar, 0001-9999, so the upstream contract proves that of a column it computes, or `on_unproved="check"` checks it on the data ([\#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).


# Nodes: composing, storing, refreshing

A source or a node pipes into a transform to build a new node, so a job reads in the order its data flows. `orders.pipe(paid).pipe(doubled_paid)` is one plan, the same as the call form `doubled_paid(paid(orders))`. The chained node fills the transform's first table parameter, and its other inputs come by keyword.

[refresh()](../reference/Node.refresh.md#sverify.Node.refresh) brings a node up to date from the changes to its sources, with the delta plans the checker derives. The results come out through [to_arrow()](../reference/Node.to_arrow.md#sverify.Node.to_arrow), [to_polars()](../reference/Node.to_polars.md#sverify.Node.to_polars), [to_pandas()](../reference/Node.to_pandas.md#sverify.Node.to_pandas) and `.table`, an Ibis table to query further. An update is a delete plus an insert:

``` python
customers = StaticSource(pa.table({"name": ["ada"], "city": ["Paris"]}), name="customers")

@sv.transform()
def cities(orders, customers):
    return orders.join(customers, orders.customer == customers.name).select(
        orders.id, customers.city)

c = orders.pipe(cities, customers=customers)   # fan-in: the other inputs by keyword
c.refresh()
customers.apply(Changes(inserts=[("cy", "Rome")]))
print(c.refresh())
# cities:
#   customers@v0→v1: 1 insert(s), 0 delete(s); Δ as applied to customers v0→v1; reads customers in place at v1, its deletes checked by customers.apply
# ...
assert c.to_arrow().to_pylist() == [{"id": 3, "city": "Rome"}]
assert c.table.filter(_.city == "Rome").count().to_pyarrow().as_py() == 1
```


## Writing steps in SQL or as plain functions

A step can also be SQL or a plain function. `sv.sql(query)` is a step whose inputs are the tables the query reads. The keyword inputs bind their own names, and the chained node binds to the one table left over. `name="orders"` names that table, and the name is checked. A plain function from Ibis tables to an Ibis table is a transform with no contract:

``` python
c2 = orders.pipe(
    sv.sql("SELECT o.id, c.city FROM customers c JOIN orders o ON o.customer = c.name"),
    customers=customers,
)                                                    # the chained node is `orders`
large = orders.pipe(lambda t: t.filter(_.amount > 20))
```

SQL is DuckDB's dialect. Sverify reads it with its own lift (SQLGlot) and writes into the plan every choice DuckDB's SQL leaves implicit: `/` divides as doubles, NULLs sort last, an integer literal is an `INTEGER`, or a `BIGINT` where it does not fit. The lift reads SELECT, WHERE, joins of every kind, subqueries and CTEs, GROUP BY with grouping sets, windows, set operations, ORDER BY, LIMIT, CASE and CAST, and the numeric, string, date and list functions of [the coverage targets](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/coverage-targets.md). It refuses the rest and says what it refused.


## Choosing the semantics

Every check uses sverify's portable semantics unless you opt into an engine's:

- `semantics="portable"`, the default, means what sverify's portable semantics computes, so a double divided by zero raises.
- `semantics="duckdb"` means what DuckDB computes, and models NaN and ±inf as DuckDB has them ([DuckDB's profile](../design/engine-profiles.md#profiles-and-shims-in-lean)). A double divided by zero raises here too, since its `±∞` would tell the two zeros apart, so either semantics needs a nonzero divisor ([test_ieee_division_zero.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_ieee_division_zero.py)).
- `semantics="polars"` reads a plan under Polars's own profile. Polars floors integer `//` and `%`, so `-7 % 2` is `1` there. The verdict under the profile is `Report.meaning`. The rest of the report is the portable route's, with the stated `FLOOR` read by the core ([Polars as a profile](../design/engine-profiles.md#polars-as-a-profile)).
- `semantics="spark"` reads an Ibis transformation as Spark 4.3.0 computes it under ANSI mode, and doubles that overflow are ±inf with no precondition. The verdict under Spark's own profile is `Report.meaning`. The rest of the report is the portable route's, `report.semantics` says `"portable"`, and the plan reaches Spark through its translation ([Spark as a profile](../design/engine-profiles.md#spark-as-a-profile)).

`sv.sql(query, semantics=...)` attaches the choice to the query. `sv.verify(..., semantics=...)` and `@sv.transform(..., semantics=...)` make it for the SQL they lift themselves: a SQL transformation and SQL conditions. An `sv.sql` expression inside an Ibis transformation keeps its own. The report says which semantics it used (`Report.semantics`, a `semantics:` line).


## Maintaining a node incrementally

A refresh maintains some nodes from a state it keeps per group or key, and recomputes the others.

A node that ends in `COUNT` and integer `SUM` per group, or in `DISTINCT`, over an input with delta rules, is maintained from a count and a sum per group. Each batch's change adds to that state (`LinearAgg.aggregate_maintained` in [`analysis/Sverify/Analysis/IncrementalAgg.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/IncrementalAgg.lean), [section 6 of the optimizations note](../design/optimizations.md#6-incremental-maintenance)). Other aggregates keep a state of their own:

- `DECIMAL` `SUM` and `AVG` keep the same state.
- `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` and `CORR` of doubles keep an exact state, rounded once, with no drift (`LinearAgg.fsum_no_drift` in [`analysis/Sverify/Analysis/IncrementalFloat.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/IncrementalFloat.lean)).
- `MIN` and `MAX` keep each group's extreme. A batch that only inserts into a group merges, and the groups it deletes from are recomputed from the new input (`ExtremeAgg.extreme_maintained` in [`analysis/Sverify/Analysis/IncrementalMinMax.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/IncrementalMinMax.lean)).

On Spark the exact state of doubles costs time. A refresh of a double `SUM` and `VAR` per group took 76-85 s at a million rows on one machine, where DuckDB took 0.7-3.1 s and Polars 1.4-2.1 s ([\#1329](https://github.com/AlexanderNenninger/sverify/issues/1329#issuecomment-7451140150), [\#2537](https://github.com/AlexanderNenninger/sverify/issues/2537), [\#2946](https://github.com/AlexanderNenninger/sverify/issues/2946)).

A filter on a double `SUM` or `AVG` that the exact state doesn't finish, as with a `LIMIT` or a window above it, or a `COUNT(DISTINCT …)` beside it, reads the engine's rounded sum. A refresh then checks first that every group's sum is away from the threshold ([the margin check](../design/float-bounds.md)), and raises a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) and stores nothing if one isn't. That is one more query per refresh over the node's inputs. It added 20 to 130 % to the time of the node's own query on 10 million rows ([\#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). To avoid it, write the aggregate to a sink of its own and filter in the next node.

A node that ends in a semi or anti join on equal keys that are not doubles keeps a count of matches per key. Once the changes of both sides are known, it reads the left input only for the keys whose count leaves or returns to 0 (`SemiDelta.semi_maintained` in [`analysis/Sverify/Analysis/IncrementalSemi.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/IncrementalSemi.lean)). A left join, a `LIMIT` and `UNNEST` have no delta rule. A node with one of them at its end is recomputed and diffed, and [status()](../reference/Node.status.md#sverify.Node.status) says so. For the other aggregates and for windows, sverify recomputes only what a batch touches where it can, as follows.

An aggregate whose input has delta rules recomputes only the groups a batch touches. Sverify takes the group keys of the input rows the batch inserts or deletes, and recomputes those groups from the new input (a semi-join on the keys). Then it replaces their rows. This holds for every measure, because an aggregate's groups are independent (see [the proved theorems](../design/proved-theorems.md)).

A projection whose window functions share one `PARTITION BY` recomputes the partitions a batch touches the same way. This needs the partition keys among the projection's columns, and an order that leaves no tie. With a time bucket among the keys, the recompute reads only the range the touched buckets cover.

A node whose result depends on [the order of tied rows](../semantics/portable-semantics.md#tie-order-and-determinism) is computed as a whole when its input changes or may have a new order, as after an `OPTIMIZE` of a Delta table. It may then take another of the tied rows. To keep such a window maintained by its partitions, add a key to its `ORDER BY` that leaves no tie, and declare that key with `sv.unique`.

[status()](../reference/Node.status.md#sverify.Node.status) says "touched groups recomputed". The refresh summary gives how many groups each batch touched ("12 touched group(s) recomputed") or "recomputed and diffed". Filters and projections over the aggregate that keep the group keys keep this strategy. Aggregates over another aggregate or a window are recomputed and diffed. A SQL step takes the strategy its query's plan allows, and one that reads `CURRENT_TIMESTAMP` or `CURRENT_DATE` is recomputed and diffed.

Window aggregates over bounded RANGE frames of one time column recompute only the rows near the change. The sum over the last five minutes per host is one such window. For a batch whose rows span `[t0, t1]`, sverify recomputes the output rows from `t0 - end` to `t1 - start` of the touched partitions (or of the whole table, without `PARTITION BY`). It reads the input rows in that span widened by the frame. This needs every window to be an aggregate with a bounded RANGE frame over the same ascending timestamp column of the input, with a frame that holds the row itself. Other windows fall back to recomputing the touched partitions, which needs a `PARTITION BY`, or to recomputing and diffing. A batch with a NULL time also falls back.

A Lean theorem proves that a window value depends only on the rows in its frame. So the touched frames equal a full recompute for inputs without ties on the partition and time columns (`TouchedFrames.framed_batch` in [`analysis/Sverify/Analysis/TouchedFrames.lean`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/analysis/Sverify/Analysis/TouchedFrames.lean)), and [status()](../reference/Node.status.md#sverify.Node.status) says "touched frames recomputed". The tests ([`test_touched_frames.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/python/tests/test_touched_frames.py)) compare every refresh with a full recompute on random streams. The streams have late rows, rows on the frame edges, and duplicate and NULL times.

Contracted nodes keep their guarantees in every state. Sverify checks their preconditions on the sources in full once, then only on each batch.


## Checking unproved postconditions on data

With `on_unproved="check"` on its transform, a node checks on its output the postconditions the checker could not prove. It checks them at every refresh: on the full result the first time, then on the rows each batch inserts, before its sink commits. Stored rows count too where they can break the condition together with a batch:

- `sv.unique` and `sv.rows_per`: the stored rows with an inserted key;
- `sv.non_overlapping`: the stored ranges that overlap an inserted one;
- `sv.references`: the rows that refer to a parent the batch deletes. A child and its parent may arrive in one batch;
- `sv.max_rows`: every row.

A violation raises [PostconditionError](../reference/errors.PostconditionError.md#sverify.errors.PostconditionError), and the refresh writes nothing.

The report marks those postconditions as checked on data. Transforms downstream may assume only the proved ones, so store such a node with `.write` before another transform reads it:

``` python
@sv.transform(ensures=[_.amount < 1_000], on_unproved="check")
def capped(orders):
    return orders.select(orders.id, orders.amount)

n = orders.pipe(capped)    # no VerificationError: checked at refresh
print(capped.report)
# Each run checks on the data:
#   output: amount < 1000
# ...
print(n.refresh())
# capped:
#   computed
#   ensures capped: (_.amount < 1000) (checked on data)
```


## Storing and sharing nodes

`.write(sink)` stores a node, as a cache in the middle of a job or as its output. It returns the stored node, which transforms downstream read as a versioned source. Without a `.write` in between, transforms fuse into one plan and the intermediate rows are never stored:

``` python
paid_orders = orders.pipe(paid).write(DeltaSink("lake/paid"))         # stored: a source
report = paid_orders.pipe(doubled_paid).write(DeltaSink("lake/report"))
print(report.refresh(engine="polars"))  # paid first, then report; each written once
# paid:
#   computed
# ...
```

[refresh()](../reference/Node.refresh.md#sverify.Node.refresh) on any node brings its whole lineage up to date, upstream first. It writes every stored node exactly once per state. To fan out, assign the shared node to a variable and pipe it into each branch. `sv.group(a, b).refresh()` refreshes several nodes against the same source versions, and a stored node they share is refreshed and written once:

``` python
totals = paid_orders.pipe(lambda t: t.group_by("customer").aggregate(n=t.count()))
print(sv.group(report, totals).refresh())  # paid is refreshed and written once
# paid:
# ...
```

You choose the engine at refresh time: `"duckdb"` (in memory), `"polars"`, `"spark"` or a Spark session. A call that names none runs on the one local engine installed, and raises where DuckDB and Polars are both installed until you pass `engine=` or set `SVERIFY_ENGINE`. The nodes keep their state while the process runs, and a stored node's table is its durable state.

For a job that refreshes every minute, log [summary()](../reference/cli.summary.md#sverify.cli.summary), one line per node. `str()` keeps the full report. A node's entry is in full when its refresh did something notable: its first refresh, a source recomputed for want of a change feed, a schema change, or a sink overwriting its table. A failed precondition raises, and its message counts the rows that failed and names what they broke; the exception's [rows](../reference/io.Fact.md#sverify.io.Fact.rows) holds up to ten examples of them. A failed postcondition reports its condition and a count only:

``` python
customers.apply(Changes(inserts=[("dan", "Oslo")]))
print(c.refresh().summary())
# cities: changes from orders v1, customers v1→v2 (change feed)
```
