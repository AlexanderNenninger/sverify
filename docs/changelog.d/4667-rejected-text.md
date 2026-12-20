### SQL the engines reject is refused

`sv.sql` refuses a `WITH` that defines a name twice, and an integer `ORDER BY` key outside the select list's positions, such as `ORDER BY 0`. DuckDB and Spark reject both, and sverify read them before ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).
