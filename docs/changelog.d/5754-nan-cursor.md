### A `from_query` source refuses a NaN in its `cursor_on` column

`max` skips a NaN, and a restart reads only the rows up to the high-water mark, so a row with a NaN `cursor_on` was lost on restore or read again by the query ([#5754](https://github.com/AlexanderNenninger/sverify/issues/5754)). The read raises `ValueError`, as it does for a NULL, and writes nothing. Give every row a number, or read the table whole with `from_frame`.
