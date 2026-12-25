### Spark refuses a plan over nanosecond timestamps before it runs

Spark holds microseconds only. The route to Spark and `to_sql("spark")` now say so for a plan
that reads a table with a `timestamp(9)` column, a list of them, or a map to them that the plan
uses. Before, the route was carried and the run refused the table, and a filtered `MAX` or
`MIN` of such a column raised `KeyError: 'timeNs'`
([#5568](https://github.com/AlexanderNenninger/sverify/issues/5568)).
