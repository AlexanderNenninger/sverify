### A FULL JOIN reads beside a column of a type sverify doesn't read

In a SQL query, `FULL JOIN` was refused with a dump of the plan as soon as its left table had a column of a type that sverify doesn't read, such as `binary`, or `VARIANT` and `TIMESTAMP_TZ` in Snowflake, though the query didn't use it. The query is read now ([#6911](https://github.com/AlexanderNenninger/sverify/issues/6911)). Where it does use the column, the error names the column and its type.
