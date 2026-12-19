### sverify-dbt keeps a table's UNPIVOT, sample and historical read

Rewriting a ref or source no longer drops its UNPIVOT, TABLESAMPLE or historical-read clause, so a model that unpivots a unique source is no longer proved unique ([#4520](https://github.com/AlexanderNenninger/sverify/issues/4520)).
