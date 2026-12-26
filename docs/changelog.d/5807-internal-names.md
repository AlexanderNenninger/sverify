### A column may have a name that sverify uses itself

Sverify adds columns of its own to the queries it runs, and a column of yours with the same
name could be read in their place. It now picks names that your columns don't have. Before, these
cases stored or returned wrong rows:

- A distinct count per hour, or another aggregate per time bucket whose touched buckets are
  computed again, over a time column named `__hi`: the changed bucket was lost. A window with a
  `RANGE` frame and no `PARTITION BY`, over a time column named `__olo`: rows were stored twice
  ([#5807](https://github.com/AlexanderNenninger/sverify/issues/5807)).
- A Delta or Iceberg sink with a column named `__sverify_pos`, in some spellings and table layouts:
  DuckDB deleted another row than the one that left
  ([#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)).
- A Delta table with column mapping, partitioned by a column named `file`: DuckDB read the column
  as `NULL` (#5801).

These cases raised an error, and work now: on DuckDB a column named `filename`,
`file_row_number` or `__sverify_file`; on Polars and Spark a column named `__sverify_file`,
`__sverify_pos` or `__sverify_hit`, and a Delta table partitioned by a column named `file`.
