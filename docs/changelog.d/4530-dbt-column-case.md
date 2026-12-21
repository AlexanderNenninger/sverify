### sverify-dbt checks a test that names a column in another case

- A test or constraint naming `ID` on a model's column `id` is checked. It was
  skipped as naming no column, though DuckDB and Spark match names in any case
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
