### A `DECIMAL(38, 0)` value of more than 38 digits is refused

DuckDB's `HUGEINT` and some Parquet writers can hold such a value ([#6872](https://github.com/AlexanderNenninger/sverify/issues/6872)). `Connection.put`, a refresh of an incremental view and `run_sharded` now raise an error that names the column. Filter these rows, or cast the column to text or `DOUBLE`.

A Parquet, Delta or Iceberg table with a `DECIMAL(38, 0)` column can also be refused when its files have no statistics: always where the column is inside a list or struct, and otherwise where sverify's DuckDB engine isn't installed. Write the files with statistics, or put the table as an Arrow table. Tables with dates have had this rule already. The stored rows of a node or view are never refused for this: sverify reads the columns and checks them.
