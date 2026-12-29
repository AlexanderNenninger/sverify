## engines.plan.asof_joins()


The as-of joins of a plan that an engine runs as its own as-of join.


Usage

``` python
engines.plan.asof_joins(plan)
```


For an engine whose translation reads the plan itself, as Polars's does: a SQL writer finds them on its own ([to_sql](sql.to_sql.md#sverify.sql.to_sql)). Outside the 1.x promise, like the rest of `sverify.engines.plan`: the fields follow the checker's.


## Parameters


`plan: dict`  
A Substrait JSON plan, parsed, in sverify's written form (the form [engine_plan](engines.plan.engine_plan.md#sverify.engines.plan.engine_plan) gives).


## Returns


`list[dict]`  
One mapping per as-of join built by [sverify.asof_join](asof_join.md#sverify.asof_join) or lifted

from `ASOF JOIN` (`_Parser.asof_shape`), as the checker lists it

`substrait-check --asof-sites`  
`json_path`, the path to the

`list[dict]`  
site's node from the root's input (steps `input`, `left`, `right`;

the join is the first join down its inputs); `keys`, the pairs of

equal columns (left, right), and `lon` and `ron`, the `on` columns,

each in its side's own numbering; `outer`, whether it is a LEFT

join; [tolerance](engines.Sharded.md#sverify.engines.Sharded.tolerance), whether its condition has one more conjunct, a

lower bound on the right `on` column. A join of another shape is

not listed and runs as the join it is.
