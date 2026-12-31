### A `HUGEINT` of more than 38 digits is refused

sverify reads a DuckDB `HUGEINT` column as `DECIMAL(38, 0)`, and its proofs give the column 38 digits. DuckDB's type goes on to about 1.7e38. So a bound such as `h <= 99999999999999999999999999999999999999.0` was proved, while a run returned a row that breaks it ([#6872](https://github.com/AlexanderNenninger/sverify/issues/6872)). `Connection.put`, a batch of an incremental view and `run_sharded` now refuse a table with such a value, on every engine. The error names the column, the number of such values and one of them. `HUGEINT` columns whose values have at most 38 digits are read as before.

The check reads each `HUGEINT` or `DECIMAL(38, 0)` column once, when the table is put. The two types look the same in Arrow. A Parquet or Delta table that the engine reads from its files is checked too, since writers store all 39 digits under `DECIMAL(38, 0)`: from the files' statistics, or else by a query over the column. In dbt nothing of sverify's reads the data, so sverify-dbt can still prove such a test wrongly. The same goes for a transform called on a table of your own DuckDB connection.

`run_sharded` now also refuses a date or timestamp outside the years 1 to 9999, as `Connection.put` does. It returned such rows before.

A node or view whose result has a list of dates or timestamps can be refreshed again, and so can one with a top-level date on Polars without DuckDB. sverify refused its own stored rows there, with advice about files ([#6891](https://github.com/AlexanderNenninger/sverify/issues/6891)). It now reads those columns and checks them.
