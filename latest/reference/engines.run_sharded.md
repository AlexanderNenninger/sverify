## engines.run_sharded()


The plan's result on all the data, computed shard by shard on Polars.


Usage

``` python
engines.run_sharded(plan: str | dict, shards: Sequence[Mapping[str, pa.Table]], broadcast: Mapping[str, pa.Table] | None = None, keys: Mapping[str, Sequence[str]] | None = None, unique: Mapping[str, Sequence[Sequence[str]]] | None = None, reproducible: Lenses | None = None, max_workers: int | None = None, tolerance: Literal[False] = False) -> pa.Table
 
engines.run_sharded(plan: str | dict, shards: Sequence[Mapping[str, pa.Table]], broadcast: Mapping[str, pa.Table] | None = None, keys: Mapping[str, Sequence[str]] | None = None, unique: Mapping[str, Sequence[Sequence[str]]] | None = None, reproducible: Lenses | None = None, max_workers: int | None = None, tolerance: Literal[True]) -> Sharded
```


This is [sverify.engines.run_sharded](engines.run_sharded.md#sverify.engines.run_sharded).

Each shard maps the split tables, the same ones on every shard, to its rows on that shard; `broadcast` holds the other tables. The result equals the plan's on the concatenated shards, as a bag (row order is not kept). `SUM` and `AVG` of doubles round as the split makes them, so they are split only where [reproducible](types.Route.md#sverify.types.Route.reproducible) accepts doubles within a tolerance: within the proved bound τ, which `tolerance=True` reports, or within a stated tolerance that every row's τ meets.

Before running, the split keys and [unique](unique.md#sverify.unique) column sets are checked on the data.


## Parameters


`plan: str | dict`  
A front end's Substrait JSON plan, as a string or parsed: a report's [internal_plan](Node.internal_plan.md#sverify.Node.internal_plan) or [substrait_json](engines.plan.substrait_json.md#sverify.engines.plan.substrait_json)'s output. The checker's written form ([written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan), a node's [internal_plan](Node.internal_plan.md#sverify.Node.internal_plan)) is read as a front end's too: the shards keep their row checks, so they stop where its 64-bit arithmetic over narrow columns passes the columns' width.

`shards: Sequence[Mapping[str, pa.Table]]`  
One mapping per shard, from each split table to its rows on that shard. The tables are the mappings' keys, the same on every shard.

`broadcast: Mapping[str, pa.Table] | None = None`  
The other tables the plan reads, each the same on every shard. Default: none.

`keys: Mapping[str, Sequence[str]] | None = None`  
Split keys, as a mapping from sharded table name to columns: rows with equal values on them are always on the same shard. Default: none.

`unique: Mapping[str, Sequence[Sequence[str]]] | None = None`  
Keys of whole tables, as a mapping from table name to a list of column sets. They let windows run on each shard. Default: none.

`reproducible: Lenses | None = None`  
What the result must match, as `sv.equivalent(...)` states it, the type [Report.run](Report.run.md#sverify.Report.run) and the sinks take. Its [floats](types.Lenses.md#sverify.types.Lenses.floats) decides the doubles: `"exact"` refuses `SUM` and `AVG` of doubles; `"plan"` splits them within the proved bound τ; `sv.within(...)` splits them and raises where a row's τ exceeds the tolerance. The result is a bag with the other components at their defaults, so a lens that asks for more (`rows="sequence"`, say) is refused. Default None: exact.

`max_workers: int | None = None`  
The number of threads running shards in parallel. Default: four more than the machine's processors, at most 32.

`tolerance: bool = ``False`  
Return a [Sharded](engines.Sharded.md#sverify.engines.Sharded): the result, with the tolerance τ of each split double per row (see the module docstring). Default: False.


## Returns


`pa.Table | Sharded`  
The plan's result, as an Arrow table, or with `tolerance=True` a

[Sharded](engines.Sharded.md#sverify.engines.Sharded) holding it.


## Raises


`ValueError`  
The plan's result would depend on how the rows are split ([sverify.errors.NotShardable](errors.NotShardable.md#sverify.errors.NotShardable), a `ValueError`, saying why); there are no shards; the shards' tables differ; [reproducible](types.Route.md#sverify.types.Route.reproducible) asks for more than a bag of rows; rows with equal split keys are on two shards; a [unique](unique.md#sverify.unique) column set has two equal rows; `keys` or [unique](unique.md#sverify.unique) name unknown columns; or a row's τ exceeds the tolerance [reproducible](types.Route.md#sverify.types.Route.reproducible) states; a table differs from the schema the plan was verified for (a NULL in a non-null column, a changed type, an integer outside its declared width).
