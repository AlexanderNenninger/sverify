### A dialect's refusals hold wherever SQL is written

`Dialect.refuse_plan` now runs in the SQL writer, on the plan being written. Until now only the route check asked it, so some SQL was written for a plan its dialect refuses. That happened through `sverify.engines.plan.to_sql`, through `Node.to_sql` on a node without a report or with a fused stage, through `Report.to_sql(optimize=True)`, and through a dialect object passed under an installed engine's name. Each of these now raises `Unsupported`, with the dialect's reason (#4606).
