### Spark SQL: date and timestamp columns, and `BETWEEN`

`verify` reads `DATE`, `TIMESTAMP` and `TIMESTAMP_NTZ` columns in Spark SQL: in the output, as a key of `ORDER BY`, `GROUP BY`, a join or a window, in comparisons with a column of the same type, and in `min`, `max` and `count`. So it reads `row_number() OVER (PARTITION BY id ORDER BY updated_at DESC)`. It also reads `x BETWEEN a AND b`, for numbers and these columns. Date and timestamp literals, casts, arithmetic and a comparison with a string, `d = '2024-02-29'`, are still refused ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).

Two forms that Spark rejects are refused now: a comma in parentheses that start with a query, `((SELECT …) y, u) s`, and a list that names too few columns of a join in parentheses, `((SELECT …) y JOIN u ON …) s(p)`. SQLGlot reads the comma as a `CROSS JOIN`, so write that one as `JOIN u ON true`.

An integer offset of a `RANGE` frame needs a number or a date as its sort key. Over a timestamp, a time, text, a boolean or a list, which DuckDB rejects, it is refused in DuckDB SQL too.
