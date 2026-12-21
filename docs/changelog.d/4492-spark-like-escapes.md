### Spark LIKE reads every escape

A LIKE pattern that escapes a character other than `%`, `_` or the backslash, such as `\a`, or a backslash before a newline, now runs on Spark and matches as on DuckDB. Spark used to raise `INVALID_FORMAT.ESC_IN_THE_MIDDLE` ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
