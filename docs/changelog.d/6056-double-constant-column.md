### Casts and date functions over a constant's column

- `year`, `date_trunc` and a month added to a column that holds a constant date run now. They were refused with
  `CAST to DOUBLE needs an integer, not float` ([#6049](https://github.com/AlexanderNenninger/sverify/issues/6049)).
- A cast to `BIGINT` of a column that holds a constant timestamp gives the integer on DuckDB. It
  returned the timestamp itself, under a proved verdict ([#6106](https://github.com/AlexanderNenninger/sverify/issues/6106)). A table stored that way
  resumes and keeps its timestamp column: write the node to a new sink. On Spark the cast is refused,
  as for every other timestamp column.
