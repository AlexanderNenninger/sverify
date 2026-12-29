### Views and tables of one name in a pipeline

These need sverify's internal `Pipeline`; a node wasn't affected.

- A view that was given the name of a table of its connection replaced that table, unless
  it read it. It is refused now ([#5696](https://github.com/AlexanderNenninger/sverify/issues/5696)).
- On DuckDB, a join could miss rows if you read one of its tables with `con.rows` between
  two batches ([#5699](https://github.com/AlexanderNenninger/sverify/issues/5699)).
