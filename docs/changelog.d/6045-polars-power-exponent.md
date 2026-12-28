### Polars refuses to store a power with a column as exponent

On Polars, a stored node with `x ** y`, where the exponent `y` is a column, could stop at a refresh
after a small update or delete, with `changes delete rows that are not in the inputs of <sink>`
([#6045](https://github.com/AlexanderNenninger/sverify/issues/6045)). Polars gives a row computed
alone other last digits than it has among many rows, so the row to take back differed from the
stored one. sverify now refuses such a node before it writes, and names the ways on: a constant
exponent, as in `x ** 3.0`, or DuckDB or Spark. A query that isn't stored runs as before. See
[Upgrading](upgrading.md#a-power-with-a-column-as-its-exponent-on-polars).

An engine plugin's `Store` has a new optional class method for this, `refuse_plan(plan)`: it raises
`UnsupportedError` for a plan that the engine can run and can't maintain. By default it refuses
nothing, and `PLUGIN_API` stays 20. `sverify.engines.plan` has a new function,
`objects`, which lists the JSON objects of a plan at any depth.
