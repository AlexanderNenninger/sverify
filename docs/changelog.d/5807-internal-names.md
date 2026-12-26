### A column may have a name that sverify uses itself

Sverify adds columns of its own to the queries it runs, and a column of yours with the same
name could be read in their place. It now picks names that your columns don't have. Before, these
cases stored or returned wrong rows:

- A distinct count per hour, or another aggregate per time bucket whose touched buckets are
  computed again, over a time column named `__hi`: the changed bucket was lost. A window with a
  `RANGE` frame and no `PARTITION BY`, over a time column named `__olo`: rows were stored twice
  ([#5807](https://github.com/AlexanderNenninger/sverify/issues/5807)).
- A constant or an expression named `__weight` in a step above a semi or anti join, which a later step
  renames: a new row got the value 1, and a deleted row could stay. Below the join, or below an
  aggregate per group, such a column raised an error
  ([#5870](https://github.com/AlexanderNenninger/sverify/issues/5870)).
- A Delta or Iceberg sink with a column named `__sverify_pos`: DuckDB could delete another row than
  the one that left, in most runs
  ([#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)).
- A Delta table partitioned by a column named `file`, on DuckDB (#5801). With column mapping, the
  column was read as `NULL`. Spelled with a capital, as in `FILE`, it was read as the path of the
  data file, with column mapping or without.

These cases raised an error, and work now: on DuckDB a column named `filename`,
`file_row_number` or `__sverify_file`; on Polars and Spark a column named `__sverify_file`,
`__sverify_pos` or `__sverify_hit`, and a Delta table partitioned by a column named `file`.

For an engine package of your own: the first column of `Scan.partitions` is now the file, under a
name that no column of the table has. Read it by position, not as `file`. `Scan.partition_values()`
and `Scan.partition_columns()` do so. A `Scan` with these columns in another order is refused.

The next refresh computes the tables that may hold such wrong rows again (the upgrading notes say
which).
