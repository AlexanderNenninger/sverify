### An engine without a profile has no bound on its doubles

An engine with a dialect and no profile got a tested translation route even
where the plan computes doubles, which nothing bounds there. Its route is now
refused where a postcondition holds a double the plan computes, or where the
plan's rows depend on one (a filter, grouping key or sort on it, or a
projection that rounds, casts or compares it). Plans without computed doubles
keep their tested route
([#4171](https://github.com/AlexanderNenninger/sverify/issues/4171)).

A route that is not refused is also one the engine's SQL writer writes:
Snowflake's routes are refused, with the writer's reason, where its writer
refuses the plan.
