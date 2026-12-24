### A Spark session needs one more setting

Spark copies a filter on a join key to the other table and evaluates it there,
also on rows that the join drops. A proved plan such as
`t JOIN u ON t.i = u.k WHERE t.i + t.i > 1` could then stop with an arithmetic
overflow ([#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)).
sverify's own Spark session now leaves out the rule that does this. If you pass
a session of your own, add the rule to its list, or the run is refused with an
`EngineSettingsError` that holds this line:

```python
spark.conf.set(
    "spark.sql.optimizer.excludedRules",
    spark.conf.get("spark.sql.optimizer.excludedRules", "")
    + ",org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints",
)
```
