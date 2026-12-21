### SQL the engines reject is refused

`sv.sql` refuses SQL that the engine rejects, where it read it before ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)):

- On every dialect: a `WITH` that defines a name twice, and an integer `ORDER BY` key outside the select list's positions, such as `ORDER BY 0`.
- On Spark:
  - a suffixed literal past its type (`128Y`), a double past its range (`1E309`) and a decimal of more than 38 digits;
  - `IN ()`;
  - a CTE that reads a CTE defined after it;
  - `SELECT *` grouped by a position;
  - a `GROUP BY` over an alias that reads another alias;
  - a table alias that names fewer columns than the table has.
