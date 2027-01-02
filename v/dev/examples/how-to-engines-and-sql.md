# Engines, SQL and routes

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

The examples run in order (`python/tests/test_readme.py`), from this setup:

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
customers = StaticSource(pa.table({"name": ["ada"], "city": ["Paris"]}), name="customers")


@sv.transform()
def cities(orders, customers):
    return orders.join(customers, orders.customer == customers.name).select(
        orders.id, customers.city
    )


c = orders.pipe(cities, customers=customers)
c.refresh()
customers.apply(Changes(inserts=[("cy", "Rome")]))
c.refresh()
```


# Engines and SQL

``` python
from sverify.engines import run

c.refresh(engine="polars")                     # or "duckdb", "spark"
snowflake_sql = c.to_sql("snowflake")          # or "duckdb", "spark"; a refusal's error says why
con = sv.connect("duckdb")                     # or run a plan on tables of your own
con.create("orders", ibis.schema({"id": "int64", "customer": "string", "amount": "int64"}),
           [(2, "bob", 5), (3, "cy", 50)])
con.create("customers", ibis.schema({"name": "string", "city": "string"}),
           [("ada", "Paris"), ("cy", "Rome")])
run(con, c.internal_plan, "polars")            # a node's plan; a report runs by report.run(con)
```

[Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write the plan a proof checked as DuckDB, Snowflake or Spark SQL. They refuse a plan that is not proved, as [refresh](../reference/Node.refresh.md#sverify.Node.refresh) and [run](../reference/Report.run.md#sverify.Report.run) refuse it. Before a query, [run](../reference/Report.run.md#sverify.Report.run) checks on the data each threshold on a sum of doubles ([Float error bounds](../design/float-bounds.md)) and each assumption in `report.assumed`. Nothing checks the data you run the SQL on, so it starts with a comment that names each of these conditions, and for an assumption its tables. The query itself also stops where it computes a value that breaks an assumption, but an engine may skip a value that the result doesn't need.

`refresh(engine=...)` picks where a node's plans run. `sv.connect(engine=...)` and `check_engine=` on a transform pick where checks on data run.

A transform also takes a table of your own Ibis connection, which is supported on DuckDB. The query then runs in that database, which the proof covers only as far as it computes like the portable semantics. For Polars, use `sv.connect("polars")`: an Ibis Polars connection computes by Ibis's own rules ([\#7056](https://github.com/AlexanderNenninger/sverify/issues/7056)). SQLite isn't supported for now.

A call that names no engine runs on the engine the environment variable `SVERIFY_ENGINE` names, or else on the only engine installed that runs plans. With DuckDB and Polars both installed, as the `polars` extra installs them, and the variable unset, such a call raises and names the installed engines. Set the variable once, for example `export SVERIFY_ENGINE=duckdb`, or name the engine in the call ([\#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)).

`semantics=` and `engine=` pair up. `semantics=` names the profile a plan is proved under, and `engine=` names the engine that runs it. A [route](#routes-classes-and-profiles) carries the proof from the one to the other. The route is `native` for `semantics="duckdb"` on `engine="duckdb"`, and `translated` from the default `semantics="portable"`.

`run(con, node.internal_plan, "spark")` runs the Spark SQL on a local session, and `run(con, node.internal_plan, session)` runs it on one you pass (the `spark` extra). The generated SQL assumes the following about the warehouse:

- DuckDB: text columns have no collation such as `NOCASE`, and the settings of [DuckDB's page](../engines/engine-duckdb.md#settings) have their defaults.
- Snowflake: time columns are `TIMESTAMP_NTZ`, strings have no collation, and tables and columns have quoted lower-case names. Snowflake has no interval type, so interval-valued expressions are refused there.
- Spark and Databricks: the session uses the settings of `sverify_spark.dialect.SPARK_CONF` (ANSI mode, a pinned time zone, NTZ timestamps, case-sensitive names), and strings use the default `UTF8_BINARY` collation.
- Both have no row order. [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) writes sorts, `LIMIT` and windows with ties and a `LIMIT`'s rows open, as the portable semantics allows (`rows="multiset"`, the default for these engines). It refuses `rows="sequence"`, the portable profile's list order, unless the report is [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic): the contract has a key on the order columns, which [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) reads from the report.
- On both, a `SUM` or `AVG` of doubles runs natively, within the plan's bound of the portable profile's correctly rounded sum.

[Engine profiles](../design/engine-profiles.md) says how the engine translations relate to the portable semantics.


# Integer division in Ibis and SQL

Ibis's `//` is `FloorDivide` and rounds toward minus infinity. Ibis's `%` and SQL's `//` and `%` truncate toward zero. So the pair `x // d` and `x % d` splits a negative `x` into a quotient and remainder that do not add back up under the portable semantics. Sverify follows each operator as its front end defines it. On `x = -7`, with `d = 2`:

| Input | `x // 2` | `x % 2` | `q * 2 + r == x` |
|----|----|----|----|
| Ibis, `semantics="portable"` or `"duckdb"` | -4 (floor) | -1 (truncated) | no |
| SQL through `sv.sql` or `sv.verify`, portable | -3 (truncated) | -1 | yes |

A plan that splits milliseconds into seconds and a remainder with `t.ms // 1000` and `t.ms % 1000` gets the identity for every non-negative `ms` and fails it for a negative `ms` that is not a multiple of 1000. State `_.ms >= 0` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), or write the plan in SQL, where both operators truncate. When one plan uses Ibis `//` and `%` on the same operands under the portable semantics or DuckDB's semantics, its report carries a hint that names the pair. [`t7b_div_mod.py`](https://github.com/AlexanderNenninger/sverify/blob/f89f83d2b3fc71848f9d5de8547475b99523b9b5/api-critique/tasks/t7b_div_mod.py) reproduces the table.


# Routes, classes and profiles

A proof is about the plan under one semantics, called a profile. The profile is the portable profile by default. `semantics="duckdb"` is what DuckDB does, and `semantics="substrait"` is Substrait's extension YAMLs, open wherever they say nothing. Each profile narrows one core, which leaves open every point where engines or Substrait differ ([core, profiles and engines](../design/core-and-profiles.md)).

An engine computes its own semantics. A route says whether the proof holds for what the engine computes. `report.run(con, engine, route="auto")` and `node.refresh(engine=..., route="auto")` pick one of three routes, and run the plan only if one applies:

| Route | When |
|----|----|
| `native` | the plan was proved under the engine's own profile (`semantics="duckdb"` on DuckDB; under `"polars"` and `"spark"` the verdict on the profile is `Report.meaning`, and runs take the portable route) |
| `translated` | the plan was proved under the portable semantics, and sverify's translation to the engine writes the portable profile's choices (the expression lowering and its shims proved against each engine's model, the writer tested: [what a proved run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)). Before 0.6 this route was [reference](../reference/io.Resolver.md#sverify.io.Resolver.reference); that spelling raises `ValueError` |
| `transfer` | the plan was proved under another profile, and at every option the plan reads, the engine's choices are within that profile's (the checker's transfer check) |

A theorem covers a run on Polars end to end when the plan is on its exact route and runs as written, over inputs that [can't change between the check of the preconditions and the run](../design/trusted-base.md#the-trusted-parts-in-detail). The route names the theorem ([\#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). A request with `semantics="polars"` runs through the portable route, with Polars's verdict beside it as [meaning](../reference/cli.ExitCode.md#sverify.cli.ExitCode.meaning).

`report.routes[engine]` records the route with its class. The class says what you can rely on. A route prints its class first, then the evidence, and the route where it is not `translated`: `shim (integer division rewritten to truncate); evidence proved by Rel.polars_sound, Lowering.polars_exact`, or `exact; transfer: verified under semantics="duckdb"; …`.

| Class (`route.cls`) | What it means for you |
|----|----|
| `exact` | every result the engine's model gives at the options the plan reads is one the proof covers |
| `observed` | the result equals one the proof covers up to the report's lenses: doubles within the plan's bound (`floats="plan"`, the default; computed from the bounds `float-bounds/` proves over the reals, [what is trusted](../design/trusted-base.md)), or what `ensures` states with `sv.equivalent(...)`, such as rows as a multiset, one zero, or a tolerance `floats=sv.within(...)` the plan's bound meets |
| `shim` | either of the above after the translation adds a small fix (a truncating division, a NULL placement); it costs an expression per row or a sort |
| [refused](../reference/types.Route.md#sverify.types.Route.refused) | none of the above: the run raises [sverify.errors.RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) and nothing runs; for a plan that is not proved, [sverify.errors.UnverifiedRunError](../reference/errors.UnverifiedRunError.md#sverify.errors.UnverifiedRunError), a [VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError) |

`route.evidence` is [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) where the plan's result on that engine follows from the engine's profile, which rests on recorded and measured facts. It is `tested` where the profile doesn't cover something the plan reads, or where a step of the proof has no theorem, and `route.why` says which ([what a proved run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)).

`route.theorems` names the proofs. `route.engine_facts` and `route.probed_version` name the engine facts and the engine version they were probed at. `print(report.details())` shows the same before any run, one `evidence:` line per engine: `evidence: polars shim, proved by Rel.polars_sound, Lowering.polars_exact on polars's model (facts …)` or `evidence: spark exact, proved on spark's model (facts spark-int-arith, …)`.

A proof "on the engine's model" proves the model the engine's facts describe, and those facts say the engine is that model. Before the plan runs, its preconditions, the inferred bounds and the assumed `SUM`s are checked on the data. A batch that breaks one raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError).

A refusal names its reason: the options where the engine's choices differ, with the facts that record them (the [ledgers](../ledgers/) list every fact). To get past a refusal, do one of these:

- Verify under the portable semantics (the default, `semantics="portable"`) in place of an engine's profile. Its translation shims most differences.
- State the lenses that hide the difference: `rows="multiset"` for row order, `zeros="canon"` for the sign of a zero.
- [Fix the member](#fixing-a-zeros-or-a-nans-member) of a zero or a NaN in the plan. A sum in another order is within the plan's bound, which a run accepts by default.
- Add the precondition the portable semantics raises on, such as a bound on a column, so the plan never meets the difference.
- Run on the other engine, or pass `route="translated"` (or another) to see why that one fails.

`report.run(..., reproducible=sv.equivalent())`, like a sink's `reproducible=`, asks for a determined result, which fixes the order of ties ([tie order](../semantics/portable-semantics.md#tie-order-and-determinism)). It refuses a plan whose result is not determined up to row order. The reason names each window, ordered aggregate or `LIMIT` where ties stay open (`str(report)`), with the `sv.unique(...)` that would close them (`report.ties`). Without `reproducible=`, the plan runs with the engine's own order of the ties, which every proof covers.

[Step 7 of Getting started](examples.md#7-check-a-plan-under-duckdbs-profile) shows a transfer and a refusal, and [how a route is chosen](../design/verifying.md) gives the rules behind them.

A postcondition can name what the result's consumer observes:

``` python
readings = sv.connect()
readings.put("t", pa.table({"k": [1, 2, 2], "x": [0.1, 0.2, 0.3]}))
t = readings.table("t")
means = sv.verify(
    t.group_by("k").aggregate(mean_x=t.x.mean()).order_by("k"),
    requires={"t": [_.x.between(-1e6, 1e6), sv.max_rows(1_000_000)]},
    ensures=[sv.equivalent(rows="sequence", floats=sv.within(abs=1e-3)), sv.unique("k")],
)
duckdb_result = means.run(readings, "duckdb", route="auto")
polars_result = means.run(readings, "polars", route="auto")
means.lenses.equal(duckdb_result, polars_result)  # True
```

Polars sums doubles in its own order, so its mean is within the plan's bound of the portable profile's. Here the bound is about `1.2e-4`, from the bounds on `x` and the row cap (`--contract`'s `epsilon`, `SubstraitLean/Epsilon.lean`). The values may cancel, so only an absolute bound holds, and the tolerance is absolute.

Doubles follow one model. Without `sv.equivalent` in `ensures`, the default lenses apply ([the table](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#the-default-observation)):

- rows and list elements are multisets;
- one zero and one NaN are read;
- doubles are within the plan's bound;
- other values are exact.

`report.lenses` prints the lenses with their bound, here `equivalent(elements='multiset', floats=plan, ≤ 1.2e-04, zeros='canon')`. `sv.equivalent(...)` states each component, and a component you leave out is exact. `floats=sv.within(abs=..., rel=..., ulps=...)` states a tolerance, and `floats="exact"` asks for the same bits. [verify](../reference/verify.md#sverify.verify) checks either against the plan's bound on each engine, or on DuckDB alone under `semantics="duckdb"`. Where no engine meets it, the plan is not proved. The report's `lenses:` line then gives the plan's bound, the reason per engine and a tolerance that would do ([step 5 of Getting started](examples.md#5-compare-doubles-within-the-plans-bound)).

A stated [floats](../reference/types.Lenses.md#sverify.types.Lenses.floats) judges the doubles in the result. It says nothing of which rows the result has. A filter on a window's `SUM` or `AVG` of doubles over the whole partition is [checked on the data](../design/float-bounds.md), also under `semantics="duckdb"`: a run stops with a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) where the sum is within its bound of the threshold. It may also stop where a partition holds an infinity or a NaN. Under `semantics="duckdb"`, a filter on a running `SUM`, or a `LIMIT` after a sort by a `SUM`, isn't checked and keeps the rows that DuckDB's own sum gives. The exact sum may keep others, and so may the next run. `reproducible=sv.equivalent()` refuses such a run.

`zeros="exact"` reads `-0.0` apart from `0.0`. [equal](../reference/types.Lenses.md#sverify.types.Lenses.equal) still takes every NaN as equal to every other. A plan meets it only where it [fixes the member](#fixing-a-zeros-or-a-nans-member). `sv.equivalent` also takes:

- `elements="multiset"`;
- `zeros="canon"`;
- `timestamps="ms"`;
- `strings="nfc"` (or `"casefold"`, `"ascii"`);
- `decimals="value"`;
- `errors="kind"`.

[Lenses.refines](../reference/types.Lenses.md#sverify.types.Lenses.refines) orders lenses component by component.

A postcondition that reads what the lenses ignore, such as `_.mean_x <= 100` under a float tolerance, is reported with [Postcondition.ignores](../reference/types.Postcondition.md#sverify.types.Postcondition.ignores). `sv.approx(_.mean_x <= 100)` allows for the tolerance. The checker names the components each condition's value depends on, from the columns it reads. A condition that depends on none the lenses ignore holds on every result equal to a proved one up to the lenses. A comparison with a constant narrowed by the tolerance, `x ≤ c - ε` for `x ≤ c`, keeps the original on every such result.

A postcondition is proved on every result the portable semantics allows, and [Postcondition.allowed](../reference/types.Postcondition.md#sverify.types.Postcondition.allowed) says so. A double `SUM` or `AVG` is one value, the exact sum rounded once, so this covers postconditions that read it. A postcondition that reads a statistical aggregate, whose value is still a choice of the portable semantics, is proved of the plan's own value, and `sv.approx` allows for the bound.

The bound grows with the row cap and the values. For a `SUM` of `n` values of at most `M` in absolute value it is about `1.1e-16 · n² · M`, and for an `AVG` that divided by `n` (`1.2e-4` above, with `n = M = 10⁶`). Tighter [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) give a tighter bound ([Float error bounds](../design/float-bounds.md)).


# Fixing a zero's or a NaN's member

An engine may return `-0.0` or `0.0` for a zero, and any NaN for a NaN ([equivalence classes](../semantics/portable-semantics.md#equivalence-classes)). The default lenses read one zero and one NaN, so the member matters only where a consumer asks for the bits. `zeros="exact"` in `sv.equivalent` does, which is also what `sv.equivalent()` means without arguments, whether it stands in `ensures` or is the `reproducible=` of [run](../reference/Report.run.md#sverify.Report.run) or of a sink. There sverify refuses to run these on an engine that leaves the member open:

- a result that is one of its input doubles, from `MIN`, `MAX`, `MODE`, `QUANTILE_DISC`, or a `GROUP BY` or `DISTINCT` key of doubles;
- a double `SUM`, `AVG` or `QUANTILE_CONT`, whose zero comes from the engine's order of additions ([\#3683](https://github.com/AlexanderNenninger/sverify/issues/3683));
- arithmetic on doubles on Polars, which returns `-0.0` for `-0.0 + 0.0` ([\#5394](https://github.com/AlexanderNenninger/sverify/issues/5394)).

If the sign of a zero doesn't matter to you, write `zeros="canon"`. Otherwise, the reason gives the projection that fixes the member:

``` python
from sverify.errors import RouteError

picked = "(SELECT k, MIN(x) AS m FROM t GROUP BY k) AS s"
schema = {"t": {"k": "int64", "x": "float64"}}
db = sv.connect()
db.put("t", pa.table({"k": [1, 1, 2], "x": [-0.0, 0.0, 1.5]}))
untied = sv.verify(f"SELECT k, m FROM {picked}", tables=schema)
try:
    untied.run(db, "duckdb", reproducible=sv.equivalent(zeros="exact"))
except RouteError as err:
    print(err)
# refused on duckdb: a rerun must give the same result: equivalent() reads the members of a class of doubles, and the plan picks one at the aggregate at relation 0: MIN($1) keeps any member of a class of doubles (0.0 and -0.0, the NaNs); a projection above it fixes the member: CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN CAST('NaN' AS DOUBLE) ELSE c END, with c the column of MIN($1)
```

Write that projection over the picked column, and the plan gives one value for each class. Every zero becomes `0.0` and every NaN the one NaN literal, which keeps its bits on each engine ([equivalence classes](../semantics/portable-semantics.md#equivalence-classes)).

``` python
tie = "CASE WHEN m = 0.0 THEN 0.0 WHEN isnan(m) THEN CAST('NaN' AS DOUBLE) ELSE m END"
tied = sv.verify(f"SELECT k, {tie} AS m FROM {picked}", tables=schema)
print(tied.deterministic)  # True
tied.run(db, "duckdb", reproducible=sv.equivalent(zeros="exact"))
```

The `CASE` goes into an outer query, as here. In the same `SELECT` as the `MIN` or the addition it doesn't fix the member, and neither does it for a `GROUP BY` or `DISTINCT` key, where only `zeros="canon"` helps. It fixes a sum or a difference; a product stays open on Polars. Beside a `LIMIT` it still fixes a sum or a difference, but not a `MIN`, a `MAX`, a `MODE` or a `QUANTILE_DISC`, wherever the `CASE` stands: there only `zeros="canon"` helps.

The `CASE` needs both its tests: without the NaN test the NaN stays open, and the plan is still refused.

A tie-down (such a projection) one CTE down carries through filters, projections, cross products and joins whose condition no open member can change, such as one on integer or string keys. So the plan may join the tied-down column's relation. The check doesn't yet recognise a tie-down over a computed value, such as `round(m)`, or one below an aggregate, a window or an unnest. Tie a `GROUP BY` key down above the aggregate ([\#2949](https://github.com/AlexanderNenninger/sverify/issues/2949)). Where the member doesn't matter to the consumer, `zeros="canon"` reads the class and needs no projection.


# Writing a transform in SQL

A transform's body can be SQL over its inputs by name. Sverify proves, composes and refreshes it like any other:

``` python
@sv.transform(
    requires={"orders": ["amount >= 0", "amount IS NOT NULL"]},
    ensures=["total >= 0", sv.unique("customer")],
)
def per_customer(orders):
    return sv.sql(
        "SELECT customer, coalesce(sum(amount), 0) AS total FROM orders GROUP BY customer",
        tables={"orders": orders},
    )


totals = orders.pipe(per_customer)  # proved here, like an Ibis transform
totals.refresh()
assert sorted(totals.to_arrow().to_pylist(), key=str) == [
    {"customer": "bob", "total": 5},
    {"customer": "cy", "total": 50},
]
```

Pass inputs by their SQL names in one mapping, for example `sv.sql(query, tables={"orders": orders, "customers": customers})`. The SQL is DuckDB's. Sverify plans it itself, through SQLGlot, with sverify's portable semantics (`semantics="portable"`, the default) or DuckDB's (`semantics="duckdb"`). It reads a subset of SQL so far ([what the SQL lift reads](../semantics/portable-semantics.md#what-the-sql-lift-reads)).

`sverify check` reads a Python file, or a `.sql` file of one query with `--schema` for its tables ([The command line](how-to-command-line.md#the-command-line)). A directory with a `dbt_project.yml` goes to [sverify-dbt](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/README.md).
