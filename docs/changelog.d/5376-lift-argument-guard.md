### SQL lift: what it doesn't read, it refuses

The SQL lift now has a list of the clauses and options it reads for each kind of SQL expression, and refuses a query with any other. Before, one that nothing looked at was ignored, and the query could be proved without it. This refuses some queries that were read:

- a `PIVOT` or `UNPIVOT` directly on a `VALUES`, which was dropped ([#5376](https://github.com/AlexanderNenninger/sverify/issues/5376)). For an `UNPIVOT`, put the `VALUES` in a CTE and label the columns;
- a cast to an `ENUM` written in the query, which was read as text, with the alphabet's order instead of the declared one ([#5377](https://github.com/AlexanderNenninger/sverify/issues/5377));
- a `ROLLUP`, `CUBE` or `GROUPING SETS` that names one column in two ways, such as `ROLLUP (b, t.b)`: DuckDB counts two grouping columns there ([#5338](https://github.com/AlexanderNenninger/sverify/issues/5338));
- a few calls that DuckDB rejects, such as `ceil(x, 1)` or `string_agg(s, ',', 'z')`.

Parentheses around a grouping key no longer matter, so `GROUPING SETS (((a), b), (a))` gives DuckDB's rows, and `ROLLUP ((a), b)` is read ([#5351](https://github.com/AlexanderNenninger/sverify/issues/5351)). A `PIVOT`, `SUMMARIZE` or `DESCRIBE` in FROM is refused with a message instead of an `AssertionError` ([#5362](https://github.com/AlexanderNenninger/sverify/issues/5362)).
