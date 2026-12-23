### An operation on a rounded double keeps its check against an infinity where the engine is not shown finite

The checker proves an operation such as `1.0 / avg(x)` finite for the exact mean, and the run then
left out its check against `±∞`. An engine's own mean may lie a few steps off the exact one, so
DuckDB could give `inf`, or `NaN` after more arithmetic, under a proved verdict. A run now keeps
the check wherever neither the engine's range for its operands nor the reference's range, widened
a little, shows the result finite, so the plan raises as it does on Polars. The route lists the
check it keeps (`Route.kept_checks`, in the route line and in the report's JSON). The verdict and
`Report.assumed` stay as they are
([#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).
