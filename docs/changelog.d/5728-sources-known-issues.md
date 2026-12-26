### Known issues: sources that can store wrong or missing rows

In each of these cases a proved node stores wrong rows, or leaves rows out, without a message. All were run
on 0.12.1 and are still open in 0.12.2.

- A new file whose column was renamed, in a directory that `from_files` reads: its rows are stored with NULL in
  the old column, and the new column is dropped. Declaring `schema=` doesn't help, and `refresh(audit=True)`
  passes although the rows are wrong. No way round is known
  ([#5746](https://github.com/AlexanderNenninger/sverify/issues/5746)).
- `float64` data in a column that the source first read as `float32`: the values are rounded to `float32`, so 0.1
  is stored as 0.10000000149011612. `refresh(audit=True)` passes although the rows are wrong. For `from_frame`,
  starting the job again stores the right values. For `from_files` no way round is known
  ([#5747](https://github.com/AlexanderNenninger/sverify/issues/5747)).
- A source's `where` that reads the clock, such as `ts <= now()`: a row that is due later never arrives, also
  after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round has been tested
  ([#5740](https://github.com/AlexanderNenninger/sverify/issues/5740)).
- A source of your own whose first `read()` returns a record batch reader or an Arrow stream, without `schema=`:
  its first batch is lost, and a restart doesn't repair it. Declare `schema=`, or return an Arrow table
  ([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)).
- An Iceberg column that is dropped and added again under its name: the sink keeps the old column's values where
  the table has NULL, also after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round
  is known ([#5732](https://github.com/AlexanderNenninger/sverify/issues/5732)).
- A NaN in the `cursor_on` column of `from_query`, if the query's engine sorts NaN above every number, as DuckDB
  does: the row is stored again at each read, and once a read returns only NaN, later rows are lost. No way round
  is known ([#5754](https://github.com/AlexanderNenninger/sverify/issues/5754)).
