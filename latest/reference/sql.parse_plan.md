## sql.parse_plan()


Read a Substrait JSON plan (as a dict) into the model, as `parsePlan` does.


Usage

``` python
sql.parse_plan(
    plan,
    dialect=None,
)
```


[dialect](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.dialect): the dialect the plan is written for. `Plan.native` then has the plan's as-of joins ([asof_joins](engines.plan.asof_joins.md#sverify.engines.plan.asof_joins)), each as the dialect's own as-of join; a plan with one the dialect does not write is refused ([native_asof](sql.Dialect.md#sverify.sql.Dialect.native_asof)). Without a dialect the plan is read as it is, for a caller that writes no SQL from it.
