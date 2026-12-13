# How to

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

Each how-to page covers one task, and [Finding a page](#finding-a-page) lists them. If you are new to sverify, start with [Getting started](examples.md), the on-ramp in ten steps, also [on the site](examples.md). The examples here run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
```

A transform states what it assumes about its inputs ([requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires)) and what it promises about its output (`ensures`). [refresh](../reference/Node.refresh.md#sverify.Node.refresh) runs the transform, here on Polars. A route says how the proof carries over to that engine ([Routes](how-to-engines-and-sql.md#routes-classes-and-profiles)):

``` python
@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
    ensures=[_.doubled >= 22, sv.unique("id")],
)
def first_contract(orders):
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)


first = orders.pipe(first_contract)  # proved here
first.refresh(engine="polars", route="auto")
print(first.to_arrow().to_pylist())
# [{'id': 3, 'doubled': 100}]
```

The [API reference](../index.md) documents every public function and class, for the released version. `poe docs-build` builds it from `python/great-docs.yml`. The [agent skills](../skills.md) document the same for coding agents that write sverify code. Install them with `npx skills add https://alexandernenninger.github.io/sverify/`, or find them in `sverify/skills/` in the wheel. The [tour](https://github.com/AlexanderNenninger/sverify/blob/v0.11.0/README.md#the-tour) covers each feature in notebooks 4 and 5.


# Using the API, in brief

``` python
import ibis
from sverify.io import DeltaSink, DeltaSource  # IcebergSource, IcebergSink likewise

sv.verify(
    "select id, amount from orders where amount > 0",
    tables={"orders": ibis.table({"id": "int64", "amount": "int64"}, name="orders")},
    ensures=["amount > 0"],
)  # SQL, checked; returns the report
# the checked plan as SQL: "snowflake", "duckdb" or "spark", or sverify.engines.UnsupportedError
first.to_sql("snowflake")

# p = DeltaSource("s3://.../orders").pipe(paid).write(DeltaSink("s3://.../paid"))  # stored
# r = p.pipe(revenue, regions=regions).write(DeltaSink("s3://.../revenue"))
# r.refresh(engine="polars"); sv.group(r, other).refresh(); r.to_pandas()
```

- `@sv.transform(requires=..., ensures=..., on_unproved="error" | "check" | "warn")` proves a contract on each call. Its `.report` says what was proved and what is known about every output column. `sv.unique(...)` states keys.
- `source.pipe(paid).pipe(revenue, regions=regions)` builds nodes left to right, in the order the data flows. The call form `revenue(paid(source), regions=regions)` is the same node. A step is a transform, SQL or a plain function. For SQL, `sv.sql(query)` binds the chained node to the one table the keywords leave over. A downstream precondition is proved from the upstream contract, and [CompositionError](../reference/errors.CompositionError.md#sverify.errors.CompositionError) names a broken link.
- Without `.write` in between, transforms fuse into one plan. `.write(sink)` stores a node, exactly once per state, and nodes downstream read the stored node as a versioned source. `refresh(engine=...)` updates the whole lineage. `sv.group(a, b)` updates several outputs against the same source versions.
- Refresh maintains filters, projections, joins (inner, cross, semi and anti), `UNION ALL` and `DISTINCT` from the changes. It also maintains `COUNT`, exact `SUM` and `AVG`, `MIN` and `MAX` per group. Another aggregate recomputes only the groups a batch touches, and a window only the partitions it touches. Anything else is recomputed and diffed ([what refresh maintains](how-to-nodes.md#nodes-composing-storing-refreshing)).
- `sverify.io` has Delta, Iceberg and in-memory sources and sinks, and base classes for your own. A [Source](../reference/io.Source.md#sverify.io.Source) implements `read(since)`, and [from_query](../reference/io.from_query.md#sverify.io.from_query), [from_frame](../reference/io.from_frame.md#sverify.io.from_frame) and [from_files](../reference/io.from_files.md#sverify.io.from_files) build one. A [Sink](../reference/io.Sink.md#sverify.io.Sink) implements `write(change)`, and [sink_from](../reference/io.sink_from.md#sverify.io.sink_from) wraps a function as one.
- `sverify.testing` has [assert_contract](../reference/testing.assert_contract.md#sverify.testing.assert_contract), [assert_engines_agree](../reference/testing.assert_engines_agree.md#sverify.testing.assert_engines_agree) and the Hypothesis strategy [cases](../reference/testing.cases.md#sverify.testing.cases) for pytest, with the plugin's `sv_engine` and `sv_source` fixtures.
- `report.run(con, engine, route="auto")` runs a proved plan on an engine by a route, and `report.routes` records the route with its class. `refresh(engine=..., route="auto")` does the same for each node.
- `sv.equivalent(...)` in `ensures` names the lenses (what a comparison of results observes). `reproducible=` on a sink says what a rerun must reproduce.
- `sverify.engines` has the engines, SQL dialects and plans. [run_sharded](../reference/engines.run_sharded.md#sverify.engines.run_sharded) runs a plan per shard and combines the results, with a proof that the result is the same. `sverify.errors` has the exceptions.

Sverify refuses some operations for now, among those [the Ibis coverage table](https://github.com/AlexanderNenninger/sverify/blob/v0.11.0/docs/coverage.md) marks ✗. They include correlated scalar subqueries in Ibis, `sample` and `random()`. An `ibis.param` is proved for every value and bound at each run, `report.run(con, params={p: 10})` ([parameters](../semantics/reference-semantics.md#parameters)).

[How it works](../design/how-it-works.md) says what is proved and what is trusted.


# Finding a page

Each how-to guide covers one task. [The map of the docs](https://github.com/AlexanderNenninger/sverify/blob/v0.11.0/docs/README.md) lists every page by its kind.

| Page | Task |
|----|----|
| [Install](how-to-install.md) | The extras, the wheels and the nightly builds |
| [Contracts](how-to-contracts.md) | State what a transform assumes and promises, and read the report |
| [Runtime errors and guards](how-to-guards.md) | Division by zero, overflow and bad casts, and the guards that rule them out |
| [Lenses](how-to-lenses.md) | Read what a verification observes, and name the lenses a result is compared under |
| [Bounds, row caps and suggested preconditions](how-to-bounds.md) | Inferred bounds, row caps, non-overlapping ranges and rows per key |
| [Checking without running, and the command line](how-to-command-line.md) | `sverify check`, its formats and exit codes, and the environment variables |
| [Nodes and composing contracts](how-to-nodes.md) | Pipe transforms into nodes, refresh them from changes, store the results |
| [Bad rows: quarantine and hold](how-to-quarantine.md) | What a refresh does with rows that break a precondition |
| [Delta Lake and Iceberg](how-to-table-formats.md) | A complete job in outline, and Delta and Iceberg sources and sinks |
| [Writing your own sources and sinks](how-to-custom-io.md) | Read and write any table with a source or sink of your own |
| [A dbt project](../dbt/how-to-dbt.md) | Check a dbt project's tests and contracts, and skip the proved tests in `dbt build` |
| [Add an engine from outside](../design/how-to-engine-from-outside.md) | Register a profile, runner or dialect from your own package |
| [Add a SQL dialect from outside](../design/how-to-sql-dialect-plugin.md) | Read another dialect's SQL into a plan from your own package |
| [Credentials](how-to-credentials.md) | Name the secrets a node uses |
| [OpenLineage](how-to-openlineage.md) | Emit lineage events with the contract |
| [Time buckets: bounded state](how-to-time-buckets.md) | Keep the state of a late-arriving stream bounded |
| [Engines, SQL and routes](how-to-engines-and-sql.md) | Run a proved plan on an engine, write its SQL, and read a route |
| [Exporting to Substrait and ODCS](how-to-export.md) | Hand the contract to other tools |
| [Proved rewrites](how-to-rewrites.md) | See which rewrites the checker applied, and turn them on or off per run |
| [Reproducible sinks, engine settings, sharding and pytest](how-to-production.md) | Run it in production and test it |
