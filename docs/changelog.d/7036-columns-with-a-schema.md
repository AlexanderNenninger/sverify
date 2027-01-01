### Fixed: a column written with its schema is read from that schema's table

A column written with its schema, such as `old.orders.k`, was read from the nearest table named `orders`, whatever its schema. In `… FROM cur.orders WHERE EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = cur.orders.k)`, sverify compared `old.orders.k` with itself, could call the query `proved`, and wrote that comparison in `to_sql` ([#7036](https://github.com/AlexanderNenninger/sverify/issues/7036)). It affects queries that read two tables of one name from different schemas without aliases.

sverify now looks the table up as DuckDB does. It refuses the column where more than one table in scope has the name, where a field of a struct may be meant, and where no table has that schema.

sverify-dbt had the same fault in Spark and Snowflake projects, for a model that writes `{{ source('old', 'orders') }}.k`: a test could be `proved`, and left out of `dbt build`, though it fails. Such a model is refused now. In a DuckDB project every model that wrote a column so was refused. sverify-dbt now reads it where one table in scope has the name.
