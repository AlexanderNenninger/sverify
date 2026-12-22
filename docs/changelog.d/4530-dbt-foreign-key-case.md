### sverify-dbt reads a foreign key's columns in any case

A `relationships` test whose `field` or column differs in case from the column of its table (`ID` for `id`, also quoted) is assumed again by the models that read both tables, as DuckDB and Spark read it. Before, the foreign key was left out as naming an unknown column ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
