### An engine's own semantics: a column of doubles that nothing compares

Under an engine's own semantics, such as `semantics="polars"`, the options on doubles (`zero_sign`, `nan_order`, `nan_equality`) stayed open wherever a double occurred in the plan, even in a column that no part of the query used. Now they count only where a comparison, a `MIN` or `MAX`, a grouping, a join, a `DISTINCT`, a window or a sort may meet a double. A filter on an integer column of a table with a `FLOAT` column has the same verdict as without that column

This also reaches the routes from the portable semantics: an integer `MAX` or `MIN` beside a column of doubles is proved on DuckDB and Spark where it was only tested, and Polars runs it without the extra step for `NaN` ([#6403](https://github.com/AlexanderNenninger/sverify/issues/6403)).
