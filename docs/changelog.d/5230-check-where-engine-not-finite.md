### An operation on a rounded double keeps its check against an infinity where the engine is not shown finite

The checker proves an operation such as `avg(x) * K` finite for the exact mean, and the run then
left out its check against `±∞`. An engine's own mean may lie a few steps above the exact one, so
DuckDB gave `inf`, or `NaN` after more arithmetic, under a proved verdict where the product is near
the largest double. A run now keeps the check wherever neither the engine's range for its operands
nor the reference's range, widened a little, shows the result finite, so the plan raises as it does
on Polars. The verdict, `Report.assumed` and the routes stay as they are
([#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).
