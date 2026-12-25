### Known issue: an `ENUM` column is read as text

A table's own `ENUM` column, and a column declared as `ENUM` in `tables=`, is read as text, as in
0.12.1 ([#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). The SQL that `to_sql`
writes leaves out a cast of an `ENUM` column to `VARCHAR`
([#5657](https://github.com/AlexanderNenninger/sverify/issues/5657)). Rank the text instead, for example
with `ORDER BY CASE s WHEN 'low' THEN 1 WHEN 'mid' THEN 2 WHEN 'high' THEN 3 END`.
