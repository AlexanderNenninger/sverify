### Spark SQL: derived tables

`verify` reads a subquery in FROM or in a join in Spark SQL, `SELECT … FROM (SELECT …) s`, and queries in parentheses in a set operation; both were refused, and had to be written as CTEs. A column list of another length than its query, `s(x)` over two columns, is refused for a derived table and for a CTE, as Spark rejects it. So is a list over a `*` whose columns the lift can't count, for a CTE too; it counts only `SELECT *` from one relation ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).
