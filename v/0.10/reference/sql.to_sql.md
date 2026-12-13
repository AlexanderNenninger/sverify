## sql.to_sql()


SQL for a Substrait JSON plan, with the semantics `Rel.eval` gives it.


Usage

``` python
sql.to_sql(
    plan,
    dialect,
    *,
    deterministic=False,
    guards=True,
    unchecked=None,
    finite=True,
    rows=None,
    asof=()
)
```


The result has the plan's output names (`RelRoot.names`, else `c0`, …), and is ordered as Lean orders it when the plan has a FETCH or a window. Raises [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for plans outside the Lean model. [sverify.engines.plan.to_sql](engines.plan.to_sql.md#sverify.engines.plan.to_sql) is its public form, which always writes every check (ruling 322).

`deterministic=True` promises that no two rows tie on any window's PARTITION BY and ORDER BY columns (what a contract report's [deterministic](types.Route.md#sverify.types.Route.deterministic) says, and what `Report.run(deterministic=True)` requires). Then windows need no ordinal tiebreak, so engines without a stable scan order can run them; FETCH still needs one.

[rows](io.Fact.md#sverify.io.Fact.rows) says what the SQL promises about the order of rows. `"multiset"` leaves it open where `Rel.Allowed` does (the observation's [rows](io.Fact.md#sverify.io.Fact.rows) of anything but `"sequence"`): ties in a sort and the rows a LIMIT keeps among them are the engine's choice, and the result is ordered only where the plan's last sort orders it. `"sequence"` writes Lean's order, ties by the input's row order, which needs a scan order the engine may not have. The default is what the engine's runner writes (`ProfilePlugin.rows`): `"multiset"` for Spark and Snowflake, `"sequence"` for DuckDB and for a dialect no engine provides.

`guards=False` leaves out the run-time checks ([Dialect.guards](sql.Dialect.md#sverify.sql.Dialect.guards)). Only pass it for a plan whose contract report is `guard_free`, and run the SQL on data that meets the contract's preconditions.

`unchecked` leaves them out of some expressions only, the check against `±∞` included: pass a contract report's `unchecked` for the same plan, and run the SQL on data that meets its preconditions (`Rel.evalG_marks`; `Expr.issues_nil_of_safe` for `±∞`). The other expressions, and every aggregate's own checks, keep theirs.


## Parameters


`plan: dict | str`  
A Substrait JSON plan, as a string or parsed (`json.loads`), such as a node's [internal_plan](Node.internal_plan.md#sverify.Node.internal_plan) or [sverify.engines.plan.written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan)'s output.

`dialect: Dialect | str`  
The engine to write SQL for, by name (`"duckdb"`, `"snowflake"`, `"spark"`), or its [Dialect](sql.Dialect.md#sverify.sql.Dialect).

`deterministic: bool = ``False`  
Promise that windows have no ties on their PARTITION BY and ORDER BY columns (`Report.deterministic`). Default: False.

`guards: bool = ``True`  
Write the run-time checks. Default: True.

`unchecked: dict | None = None`  
The expressions to write without checks, as a contract report's `unchecked` (`sverify.Report._unchecked`) for this plan. Default: None (all of them keep their checks).

`finite: Finite = ``True`  
Write the check that finite doubles do not overflow to `±∞` ([Dialect.finite](sql.Dialect.md#sverify.sql.Dialect.finite)), the reference's precondition (#575). Default: True; False for a plan verified with `semantics="duckdb"`.

`asof: Sequence[dict] = ()`  
The plan's as-of join sites as the checker reports them (`asof_checks`, [Report](Report.md#sverify.Report)'s `_asof_checks`). A dialect with [native_asof](sql.Dialect.md#sverify.sql.Dialect.native_asof) writes those it can as its ASOF JOIN, with no pair count to take (#1447). Default: none.


## Returns


`str`  
One SQL query in the dialect. It reads the plan's tables by their

names, quoted.


## Raises


`Unsupported`  
The plan is outside the Lean model, its root names do not match its columns, the dialect cannot express it, or `unchecked` is for another plan.


## Examples

The plan of a transform, as Snowflake SQL:

``` python
import json

import pyarrow as pa
import sverify as sv
from sverify.engines.plan import to_sql
from sverify.io import StaticSource

orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


@sv.transform()
def big_orders(orders):
    return orders.filter(orders.amount > 10)


print(to_sql(big_orders(orders).internal_plan, "snowflake"))
# SELECT s1."c0" AS "id", s1."c1" AS "amount" FROM (SELECT s2."c0" AS "c0", ...
```
