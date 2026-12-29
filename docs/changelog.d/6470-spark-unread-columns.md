### Spark runs beside a column the query doesn't read

A proved query stopped on Spark over a table with a `STRUCT` column that the query never names, and over an empty table with a list or map column. With a precondition on that table, the run stopped even if the query didn't read the table. Both now run. A column of a type that Spark has no form for, such as a struct, is left out of what sverify sends to Spark. A plan that names such a column stops as before.
