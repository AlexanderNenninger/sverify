### Snowflake SQL: strings with a backslash

sverify reads the escapes of a string in Snowflake SQL, such as `'it\'s'`, `'C:\\tmp'` and `'a\tb'` ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now any backslash in a string refused the query. A NUL, an octal or hexadecimal code past ASCII, an octal, hexadecimal or Unicode code with too few digits and half of a surrogate pair are refused, and so is a `LIKE` pattern whose value holds a backslash.
