### `delta_plans` refuses a table whose name or column a delta plan uses itself

For a table named `t$delta`, or one with a column `__weight`, `sverify.engines.plan.delta_plans` and
`substrait-check --delta` gave a plan that read one name as two tables. They now refuse it
([#5871](https://github.com/AlexanderNenninger/sverify/issues/5871)). A node already refused such a table.
