## engines.plan.engine_plan()


The plan [engine](io.Stored.md#sverify.io.Stored.engine)'s runner runs: `plan_json` with the aggregate shims


Usage

``` python
engines.plan.engine_plan(
    plan_json,
    engine,
)
```


of [engine](io.Stored.md#sverify.io.Stored.engine)'s profile written into it and every sort key's NULL placement stated (`substrait-check --write-engine`: `Rel.aggShims`, proved by `Rel.AllowedI.aggShims`, then `Rel.writeSorts`). `plan_json` is in the checker's written form ([written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan)), where arithmetic without a type is 64-bit (#5543). Where the engine's table allows an aggregate a behaviour the portable semantics does not, at an option the shims decide (`aggShimOptions`: a `SUM` or `AVG` of no values), the plan computes the portable profile's value itself, so the writer renders the native aggregate. A plan without an aggregate or a window function, or on an engine whose table opens none of those options (`_shims_open`), takes no checker call (`stated_plan`). Polars's translation reads every plan through here, and so does every SQL writer whose dialect sets [Dialect.engine_plan](sql.Dialect.md#sverify.sql.Dialect.engine_plan) (DuckDB's, Spark's; `writer_plan`, \#2902).


## Raises


`UnsupportedError`  
The checker cannot read the plan, or knows no engine [engine](io.Stored.md#sverify.io.Stored.engine).
