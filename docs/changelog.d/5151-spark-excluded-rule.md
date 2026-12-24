### A proved join on Spark no longer overflows on a dropped row

Spark copies a filter on a join key to the other table and evaluates it there,
also on rows that the join drops. A proved plan such as
`t JOIN u ON t.i = u.k WHERE t.i + t.i > 1` could then stop with an arithmetic
overflow ([#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)).
sverify's own Spark session now leaves out the rule that does this. A session
of your own, passed or already running in the process, runs as before, with one
`EngineSettingsWarning`. Add the rule to
its list to be safe from the overflow. From 0.13 sverify refuses a session
without it:

```python
spark.conf.set(
    "spark.sql.optimizer.excludedRules",
    spark.conf.get("spark.sql.optimizer.excludedRules", "")
    + ",org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints",
)
```
