### QUALIFY reads a column named with its table outside the window

`QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id) = 1 AND o.id > 1` was refused with "Column 'id' could not be resolved", though `id > 1` was read. It is read now, in DuckDB and Snowflake SQL, also where two joined tables have the column ([#6981](https://github.com/AlexanderNenninger/sverify/issues/6981)).
