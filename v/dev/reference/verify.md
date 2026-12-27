## verify()


Try to prove `ensures` about `query` (an Ibis table expression or a


Usage

``` python
verify(
    query,
    /,
    *,
    requires=None,
    ensures=(),
    tables=None,
    dialect=SQL_DIALECT,
    counterexamples=None,
    params=None,
    semantics=None,
    on_inferred="error"
)
```


SQL query) from [requires](ContractedTransform.md#sverify.ContractedTransform.requires), a mapping from table name to conditions.

[tables](types.Counterexample.md#sverify.types.Counterexample.tables) gives the input schemas; it is only needed for SQL transforms. For each unproved postcondition, up to `counterexamples` small inputs are tried for one that breaks it (`sverify.counterexample`); 0 skips that.

A proof is about the plan [transform](transform.md#sverify.transform) compiles to, under `Rel.eval`. An Ibis expression compiles with sverify's own producer, so it means what `docs/portable-semantics.md` ("The Ibis frontend") says, whichever Ibis backend it came from; where Ibis backends disagree (`%` on Polars, `-0.0 == 0.0` on some backends, …), no backend's `execute` is guaranteed to match. [sverify.engines.run](engines.run.md#sverify.engines.run) runs the verified plan with that meaning (or fails) on DuckDB and Polars. A SQL string is SQL in [dialect](types.Reading.md#sverify.types.Reading.dialect), DuckDB's by default, and a SQL condition is DuckDB's SQL whatever the dialect. Both are lifted by `sverify.sql_lift` with [semantics](io.Stored.md#sverify.io.Stored.semantics): the portable semantics by default, or what DuckDB computes with `semantics="duckdb"`. The report says which (`Report.semantics`). Where the portable semantics reads the SQL differently from DuckDB on a value, the lift refuses it with a hint (`CAST(x AS BIGINT)` of a double: write `CAST(round(x) AS BIGINT)`) or the report lists it (`Report.dialect_differences`).

Unlike [transform](transform.md#sverify.transform), [verify](verify.md#sverify.verify) checks nothing on data and raises nothing when a postcondition is unproved: it returns the report.

To get the rows that were proved, run the report ([Report.run](Report.run.md#sverify.Report.run)), not the expression: Ibis on DuckDB rounds a `Decimal` with more than three decimals, so its own `execute` can give rows that break a postcondition (#5149).


## Parameters


`query: Transform | Query`  
The transformation, as an Ibis table expression, a SQL query, or a [sverify.openlineage.Query](openlineage.Query.md#sverify.openlineage.Query) read from the events of a dbt or Airflow job (its [schema](Node.schema.md#sverify.Node.schema) facets are the tables, and its dialect picks the lift).

`requires: Mapping[Any, Sequence[Condition]] | Sequence[Condition] | None = None`  
Preconditions, as a mapping from input table name to its conditions (Ibis expressions, SQL snippets, [unique](unique.md#sverify.unique) or [references](references.md#sverify.references)), or, for a transformation with one input, a list of its conditions. An unbound `ibis.param` is a key too, with Ibis conditions over parameters, where `_` is the parameter (`{threshold: [_ > 0]}`). They are assumed, not checked. Default: none.

`ensures: Sequence[Condition] = ()`  
Postconditions on the output to prove, including [unique](unique.md#sverify.unique) keys. Default: none, which still reports the facts and possible runtime errors.

`tables: Mapping[str, Any] | None = None`  
Input schemas by table name, as Ibis schemas, anything `ibis.schema` accepts, Ibis tables, or mappings of column names to type names (`{"id": "BIGINT", "name": "VARCHAR NOT NULL"}`), read as [dialect](types.Reading.md#sverify.types.Reading.dialect) names them for a SQL query, so in DuckDB's `"INT8"` is BIGINT and `"FLOAT"` is REAL. Needed for SQL transforms; an Ibis expression's own tables are found from it.

`dialect: str = SQL_DIALECT`  
The dialect of a SQL query, and of the type names in its [tables](types.Counterexample.md#sverify.types.Counterexample.tables), as `sverify.sql(dialect=)` takes it: `"duckdb"` (the default), `"spark"` with sverify-spark, or `"snowflake"` with sverify-snowflake. The report is the one `sv.sql(query, dialect=..., tables=...)` gives over those tables. A SQL condition in [requires](ContractedTransform.md#sverify.ContractedTransform.requires) or `ensures` stays DuckDB's SQL: it states a fact about data, and means the same beside any query.

`counterexamples: int | None = None`  
How many small inputs to try per unproved postcondition when searching for one that breaks it; 0 skips the search. Default: the `SVERIFY_COUNTEREXAMPLES` environment variable, else 200 (`default_counterexamples`).

`params: Mapping[ir.Scalar, Any] | None = None`  
Values for the `ibis.param`s of an Ibis transform, as Ibis's `execute(params=...)` takes them. The report is about the transform with these values (`bind_params`). A parameter left out is any value of its type, NULL included unless the type is non-null (`ibis.param("!int64")`), and each run binds it (`Report.run(params=...)`).

`semantics: Semantics | None = None`  
What the SQL [verify](verify.md#sverify.verify) lifts means, the transformation if it is a SQL string and every SQL condition: `"portable"` (the default), sverify's portable semantics (the portable profile), where an operation that would create a NaN raises; or `"duckdb"`, what DuckDB computes, NaN and ±inf included. An `sv.sql` expression inside an Ibis transformation keeps its own [semantics](io.Stored.md#sverify.io.Stored.semantics). Unstated (None), it is the one semantics every `sv.sql` step of the transformation names (`sv.sql(..., semantics="duckdb")`), else `"portable"`. `"polars"` and `"spark"` name the engine's own profile: the report's [meaning](cli.ExitCode.md#sverify.cli.ExitCode.meaning) is the verdict under it, and the rest of the report is the portable route's, which runs rest on (`Report.semantics` is `"portable"`). `"substrait"` checks an Ibis transformation under Substrait's own semantics (`Profile.substrait`): the proof under the portable semantics holds there where Substrait allows nothing more at the options the plan meets, and the report lists the options where it allows more.

`on_inferred: OnInferred = ``"error"`  
What a precondition sverify infers does. sverify infers the bounds on input columns that rule out integer overflow (`infer_bounds`: `amount * 2` on BIGINT needs `_.amount < 2**62`) and the `IS NOT NULL`s a postcondition needs ([Report.needs](Report.needs.md#sverify.Report.needs)). `"error"` (the default): the plan is not proved without it, and the report says where it came from and how to state it ([Report.needs](Report.needs.md#sverify.Report.needs)). `"warn"`: it is assumed, checked on the data before each run, and a warning names it ([sverify.errors.InferredWarning](errors.InferredWarning.md#sverify.errors.InferredWarning)). `"ignore"`: it is assumed and checked without a warning. `"off"`: nothing is inferred or assumed, so an integer `SUM` that may leave 64 bits, or a double operation that may overflow to ±inf, is an error too, which the other values check on the data while the job runs (`Report.assumed`); each [Issue.hint](types.Issue.md#sverify.types.Issue.hint) suggests a bound.


## Returns


`Report`  
A [Report](Report.md#sverify.Report) with the status of each postcondition, the possible

runtime errors, and what is known about each output column.


## Raises


`TypeError`  
[dialect](types.Reading.md#sverify.types.Reading.dialect) is given with an Ibis expression or a [Query](openlineage.Query.md#sverify.openlineage.Query), or `params` with a SQL query.

`ValueError`  
[dialect](types.Reading.md#sverify.types.Reading.dialect) is not one an installed package reads, [requires](ContractedTransform.md#sverify.ContractedTransform.requires) names an unknown table, [unique](unique.md#sverify.unique) or [references](references.md#sverify.references) names an unknown column or table, a parameter's condition is refused (`_context.stated`), a condition on a table or a postcondition reads an unbound parameter, or the checker fails on the request (for example on a plan outside the Lean model).


## Examples

A SQL query (DuckDB's SQL), with its input schema:

``` python
import ibis
import sverify as sv
from ibis import _

orders = ibis.table({"id": "int64", "amount": "int64"}, name="orders")

report = sv.verify(
    "select id, amount from orders where amount > 0",
    tables={"orders": orders},
    ensures=["amount > 0"],
)
report.verdict  # Verdict.PROVED
```

An Ibis expression, with preconditions:

``` python
report = sv.verify(
    orders.select(orders.id, total=orders.amount + 1),
    requires={"orders": [_.amount >= 0]},
    ensures=[_.total >= 1],
)
str(report.facts["total"])  # 'an integer ≥ 1'
```
