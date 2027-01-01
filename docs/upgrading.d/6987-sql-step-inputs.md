### Results of SQL steps read through Ibis may change

If a transform uses `sv.sql(query, tables=…)` and you read its result as an Ibis table, such as with `.execute()` or `.to_pyarrow()`, run it again and compare the rows ([#6987](https://github.com/AlexanderNenninger/sverify/issues/6987)). Earlier releases returned wrong rows, also for a `proved` transform, in two cases: the query has a CTE that reads an input and the database has a table of that input's name, or an input has the name of another input's table. Tables you wrote from such a result need to be built again.
