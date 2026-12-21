### Snowflake checks a timestamp plus an interval

The Snowflake SQL for a timestamp plus or minus an interval now raises past ±(2⁶³ − 2) microseconds, as the DuckDB and Spark SQL do ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
