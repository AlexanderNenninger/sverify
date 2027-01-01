### Results of SQL steps read through Ibis may change

If a transform uses `sv.sql(query, tables=…)` and you read its result as an Ibis table, such as with `.execute()` or `.to_pyarrow()`, compare its rows with an earlier run ([#6987](https://github.com/AlexanderNenninger/sverify/issues/6987)). They were wrong where the query has a CTE that reads an input and the database has a table of that input's name, or where an input has the name of another input's table.
