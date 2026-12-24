### Spark SQL: subqueries in expressions

`verify` reads scalar subqueries in Spark SQL, such as `(SELECT max(k) FROM u)`, correlated ones among them, and `[NOT] IN (SELECT …)` and `[NOT] EXISTS (SELECT …)` in WHERE, under AND and OR. As a value, such as a column of the output, `IN` and `EXISTS` of a subquery stay refused: Spark's `IN` gives FALSE for some rows where SQL gives NULL. A subquery in a join's condition is refused too ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).
