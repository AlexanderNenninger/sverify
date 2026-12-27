### An engine's own semantics: keys without doubles

Under an engine package's own semantics, such as `semantics="snowflake"`, a plan with a `GROUP BY`, a join or a window can now be proved where no double occurs in it. Until now every such plan was left open at `zero_sign`, even with integer and text keys. A plan that reads a table with a double column stays open there. Nothing changes for DuckDB, Polars and Spark.
