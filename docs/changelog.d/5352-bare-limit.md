### A LIMIT without ORDER BY holds on DuckDB 2.0

DuckDB 2.0 can lose a `LIMIT` without an `ORDER BY` over an outer join, and a
proved plan then returned more rows than the report promised
([#5352](https://github.com/AlexanderNenninger/sverify/issues/5352)). It happens
on stored tables, where a condition on the join's optional side lies outside the
values DuckDB's statistics hold. sverify now writes such a limit as
`LIMIT n OFFSET 0`, which DuckDB keeps.
