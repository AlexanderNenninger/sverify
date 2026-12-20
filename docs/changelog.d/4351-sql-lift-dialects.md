### SQL lift: Spark and T-SQL read as their engines do

The Spark and T-SQL lifts read these queries as Spark and the Fabric Warehouse do ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- Spark: a decimal literal is typed by its unscaled digits, so `0.` followed by 38 digits is a `DECIMAL(38, 38)` and no longer a `DOUBLE`. A nested `COALESCE` evaluates only the arguments it needs, and `CASE … END + 1` lifts.
- T-SQL: a nested simple `CASE` lifts. `-2147483648` is refused, since T-SQL reads it as a decimal, not an `int`. An output alias in `WHERE`, `GROUP BY` or `HAVING` is refused, since T-SQL does not bind it there.
- Spark with case-sensitive names: a CTE whose name matches a table's only in case is refused.
