### Names in WHERE are read as the engine reads them

In a join, `SELECT l.a AS a … WHERE a > 0` lifted, though DuckDB and T-SQL raise on the ambiguous `a`. In Spark and Fabric SQL, an output alias in WHERE lifted, though their WHERE reads no alias. The SQL lift now refuses both, and asks to qualify the column or to write the aliased expression ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).
