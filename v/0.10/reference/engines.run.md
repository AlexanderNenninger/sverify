## engines.run()


Run a plan in Lean's written form on [engine](io.Stored.md#sverify.io.Stored.engine) (default: the


Usage

``` python
engines.run(con: Connection, plan: str, engine: Engine | Any = None, keep: Literal[False] = False, finite: Finite = True, tie_free: bool = False, asof: Sequence[dict] = (), credentials: Mapping[str, Any] | None = None) -> pa.Table
 
engines.run(con: Connection, plan: str, engine: Engine | Any = None, keep: bool, finite: Finite = True, tie_free: bool = False, asof: Sequence[dict] = (), credentials: Mapping[str, Any] | None = None) -> pa.Table | Resident
```


connection's), over the tables of `con`. `"spark"` runs it on the local Spark session (`sverify_spark.engine.session`), and a Spark session as [engine](io.Stored.md#sverify.io.Stored.engine) runs it there. Any other engine an installed package registers (`sverify.profiles`, `ProfilePlugin.runner`) runs by its name, or on a session of it, through that package's runner.

DuckDB runs the SQL [sverify.engines.plan.to_sql](engines.plan.to_sql.md#sverify.engines.plan.to_sql) writes for the plan, Polars a translation to a lazy frame, Spark the Spark SQL [sverify.engines.plan.to_sql](engines.plan.to_sql.md#sverify.engines.plan.to_sql) writes in Spark's dialect (`sverify_spark.dialect.SPARK`); each gives the result `Rel.eval` gives. A plugin engine runs what its package's runner writes. This is [sverify.engines.run](engines.run.md#sverify.engines.run).


## Parameters


`con: Connection`  
The connection whose tables the plan reads.

`plan: str`  
A plan in Lean's written form (a node's [plan](io.Stored.md#sverify.io.Stored.plan), or [sverify.engines.plan.written_plan](engines.plan.written_plan.md#sverify.engines.plan.written_plan)'s output).

`engine: Engine | Any = None`  
`"duckdb"`, `"polars"`, `"spark"`, a Spark session, or the name or a session of an engine a plugin package registers. Default: the connection's engine.

`keep: bool = ``False`  
On DuckDB, leave the result in DuckDB, as a `Resident` table. Other engines ignore it. Default: False.

`finite: Finite = ``True`  
On DuckDB, Polars and Spark, check that no operation on finite doubles gives `±∞` (`Issue.infinite`), the reference's precondition. Default: True; [Report.run](Report.run.md#sverify.Report.run) passes `"aggregates"` for a plan verified with `semantics="duckdb"`, which allows an operation's `±∞` but not an aggregate's (ruling 200 A4(2)); False writes no check.

`tie_free: bool = ``False`  
On Spark, the plan's windows have no ties on data that meets its preconditions (a proved report's [deterministic](types.Route.md#sverify.types.Route.deterministic)), so they run with the sort keys alone ([to_sql](sql.to_sql.md#sverify.sql.to_sql)'s [deterministic](types.Route.md#sverify.types.Route.deterministic)). Default: False; [Report.run](Report.run.md#sverify.Report.run) and a stored node's refresh pass the report's fact.

`asof: Sequence[dict] = ()`  
The plan's as-of join sites, as the checker reports them (`asof_checks`): on DuckDB, the plan's as-of joins run as its ASOF JOIN where the writer can ([to_sql](sql.to_sql.md#sverify.sql.to_sql)'s `asof`). Other engines are not given any. Default: none.

`credentials: Mapping[str, Any] | None = None`  
For an engine whose runner takes secrets (`ProfilePlugin.credentials`): a secret's name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)) by keyword, in place of the plugin's default name. The runner gets each as a [Secret](io.Secret.md#sverify.io.Secret), never a value. Default: the plugin's names, which [Report.run](Report.run.md#sverify.Report.run) and a refresh always use.


## Returns


`pa.Table | Resident`  
The result as an Arrow table, with the plan's output names; with

`keep` on DuckDB, a `Resident` table.


## Raises


`ValueError`  
[engine](io.Stored.md#sverify.io.Stored.engine) is unknown, the checker rejects the plan, or [credentials](Node.credentials.md#sverify.Node.credentials) names a secret the engine's runner does not take.

`ImportError`  
The engine is an extra that is not installed.

`sverify.engines.UnsupportedError`  
The plan uses something the engine's SQL dialect cannot express (DuckDB, Spark). Polars refuses what its translation does not cover with a `ValueError` of its own.


## Examples

The plan of a transform, on every engine:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from sverify.engines import ENGINES, run
from sverify.io import StaticSource

orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


@sv.transform()
def big_orders(orders):
    return orders.filter(orders.amount > 10)


plan = big_orders(orders).internal_plan  # the plan the checker proved

con = sv.connect()
con.create("orders", ibis.schema({"id": "int64", "amount": "int64"}), [(1, 30), (2, 5)])
for engine in ENGINES:
    assert run(con, plan, engine).to_pylist() == [{"id": 1, "amount": 30}]
```
