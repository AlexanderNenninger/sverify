### sverify-dbt refuses what it would have read wrongly

- A table read with `PIVOT`, `UNPIVOT`, a historical read or `TABLESAMPLE` is
  refused. The rewrite dropped the modifier, so a test could be proved on rows
  the model does not read
  ([#4520](https://github.com/AlexanderNenninger/sverify/issues/4520)).
- An enforced contract's columns are read in the order dbt creates the table
  in, the order of the contract, not the order of the model's `SELECT`
  ([#4526](https://github.com/AlexanderNenninger/sverify/issues/4526)).
- A snapshot is read only with its catalog: dbt adds columns to it, so the
  columns its YAML declares are not its table
  ([#4527](https://github.com/AlexanderNenninger/sverify/issues/4527)).
