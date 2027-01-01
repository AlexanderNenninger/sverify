### Fixed: a column written with its schema is read from that schema's table

A column written with its schema, such as `old.orders.k`, was read from the nearest table named `orders`, whatever its schema. In `… FROM cur.orders WHERE EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = cur.orders.k)`, sverify compared `old.orders.k` with itself, could call the query `proved`, and wrote that comparison in `to_sql` ([#7037](https://github.com/AlexanderNenninger/sverify/issues/7037)). It affects queries that read two tables of one name from different schemas without aliases.

sverify now looks the table up as DuckDB does. It refuses the column where more than one table in scope has the name, where a field of a struct may be meant, and where no table has that schema. sverify-dbt does the same for a model that writes `{{ source('old', 'orders') }}.k`, where a test could be `proved` wrongly.

A SQL step that writes a column so, such as `main.orders.k`, also runs through Ibis now. It had failed with `Referenced table "main.orders" not found` ([#7020](https://github.com/AlexanderNenninger/sverify/issues/7020)).
