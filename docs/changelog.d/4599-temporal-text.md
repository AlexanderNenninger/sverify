### Date and timestamp text DuckDB rejects is refused

The SQL lift read date and timestamp text with Python's `fromisoformat`, which also reads forms DuckDB rejects, such as `'2024-01-01x10:00:00'`, `'20240101'`, an hour alone or a week date. Casts and `generate_series` bounds now read only the forms DuckDB reads, and refuse the rest ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).
