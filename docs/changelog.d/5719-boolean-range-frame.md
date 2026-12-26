### A `RANGE` window over a boolean is proved where its key is bounded

`min`, `max`, `first_value`, `last_value`, `bool_and` and `bool_or` of a boolean over a
`RANGE` frame with offsets and an integer key, such as `min(b) OVER (ORDER BY k RANGE BETWEEN
1 PRECEDING AND CURRENT ROW)`, always reported a possible runtime error, whatever bound `k` had.
A bound on the key, such as `k BETWEEN 0 AND 1000`, now clears it, as it does for a number, and
the report suggests that bound
([#5719](https://github.com/AlexanderNenninger/sverify/issues/5719)).
