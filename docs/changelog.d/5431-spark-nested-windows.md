### Spark SQL: windows in a derived table or a CTE

The Spark SQL lift judged a nested query's windows by the query around it. So it refused a named window inside a derived table or a CTE ("the window w is not defined"), and a `GROUP BY` ordered by an aggregate over an input that has a window function. Both are read now, as Spark runs them ([#5431](https://github.com/AlexanderNenninger/sverify/issues/5431)).
