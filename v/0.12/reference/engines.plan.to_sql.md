## engines.plan.to_sql()


SQL for a plan in sverify's internal form, with the semantics


Usage

``` python
engines.plan.to_sql(
    plan, dialect, *, deterministic=False, finite=True, rows=None
)
```


`Rel.eval` gives it, every run-time check written.

The SQL leaves no check out: a plan runs without its checks only inside [Report.run](Report.run.md#sverify.Report.run), which checks the preconditions on the same data first (ruling 322).


## Parameters


`plan: dict | str`  
A Substrait JSON plan, as a string or parsed (`json.loads`), such as a node's [internal_plan](Node.internal_plan.md#sverify.Node.internal_plan) or [written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan)'s output.

`dialect: Any`  
The engine to write SQL for, by name (`"duckdb"`, `"snowflake"`, `"spark"`), or its [Dialect](sql.Dialect.md#sverify.sql.Dialect).

`deterministic: bool = ``False`  
Promise that no two rows tie on any sort's keys or any window's PARTITION BY and ORDER BY columns (`Report.deterministic`). Default: False.

`finite: bool | Literal[``"aggregates"]`` = ``True`  
Write the check that finite doubles do not overflow to `±∞`, the portable profile's precondition (#575). Default: True. `"aggregates"` for a plan verified with `semantics="duckdb"`: an operation's `±∞` is DuckDB's value there, and an aggregate's sum, which can overflow where the exact sum does not, keeps the check, as a run of such a plan does. False writes no check.

`rows: Literal[``"sequence", `<span class="st">`"multiset"``] | None`</span>` = None`  
`"multiset"` leaves the order of rows open where the portable semantics does; `"sequence"` writes the portable profile's order. Default: what the engine's runner writes.


## Returns


`str`  
One SQL query in the dialect, reading the plan's tables by their

names.


## Raises


`sverify.errors.UnsupportedError`  
The plan is outside the model, or the dialect cannot express it.
