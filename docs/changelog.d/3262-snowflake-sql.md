### Snowflake SQL

`sv.sql(query, dialect="snowflake")` and `sverify check --dialect snowflake` read Snowflake SQL with sverify-snowflake: `SELECT`, joins, `GROUP BY`, `QUALIFY` over `ROW_NUMBER`, `CASE`, `IFF`, `COALESCE`, casts between numbers, and `COUNT`, `MIN`, `MAX` and `SUM` of whole numbers. Arithmetic, `AVG`, other window functions, text functions and semi-structured data are refused by name ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). The report names the Snowflake versions and parameters the reading assumes. sverify-dbt doesn't check Snowflake projects yet, and a Snowflake query from an OpenLineage event is still refused.

Every run on a Snowflake session, also of a query that isn't Snowflake SQL, is now refused where `DEFAULT_NULL_ORDERING` or `TIMESTAMP_TYPE_MAPPING` differs from Snowflake's default. The first only warned before, and the second wasn't checked. The error names the `ALTER SESSION SET` that restores the default.
