### A running node follows a source column that starts to allow NULL

- If a source column that was `NOT NULL` starts to allow NULL and a NULL arrives, a running node without a contract now
  goes on and lets the sink's column be NULL, as a restarted one does. Before, each refresh stopped, with a
  `PostconditionError` on DuckDB and a `SchemaError` on Polars
  ([#6662](https://github.com/AlexanderNenninger/sverify/issues/6662)).
- If a source adds a column and also has a NULL in a column that it still calls `NOT NULL`, a running node now refuses
  the rows with a `PreconditionError` that names the column, as a new node does. Before, a node without a contract
  went on with the NULL ([#6661](https://github.com/AlexanderNenninger/sverify/issues/6661)).
