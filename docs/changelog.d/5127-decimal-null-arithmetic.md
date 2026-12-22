### Decimal arithmetic on a NULL literal runs

sverify proved `-CAST(NULL AS DECIMAL(10,2))`, and `abs`, `+`, `-` and `*` with such a literal, and then refused to write their SQL. They now run on the SQL engines and give NULL. ([#5127](https://github.com/AlexanderNenninger/sverify/issues/5127))
