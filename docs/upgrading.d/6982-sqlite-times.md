### Timestamps and times on your own SQLite connection are refused

A transform called on a table of your own SQLite connection now raises `UnsupportedError` where it, its `requires` or its `ensures` use a `TIMESTAMP`, `TIMESTAMPTZ` or `TIME` column, or compute such a value ([#6982](https://github.com/AlexanderNenninger/sverify/issues/6982)). `check_requires=False` doesn't skip this. Read the tables into `sv.connect()` and run the transform on DuckDB, or declare the column as text or as a number.
