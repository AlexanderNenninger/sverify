### sverify-dbt reads a key and a suggestion comment as dbt does

A `unique` test whose column differs in case from the model's (`ID` for `id`) is checked and carries downstream as a key, as DuckDB and Spark read the name. A suggestion whose reason runs over several lines stays a comment, where its second line could end the comment and be read as YAML ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530), Q45 and Q73).
