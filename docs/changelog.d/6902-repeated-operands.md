### Shorter SQL for functions in each other

A check that sverify writes into the SQL can read its operand several times, so each
function around another one multiplied the text. The operand is now computed once, in a
subquery, also for string functions, `%`, shifts, timestamps with intervals, `abs`,
`COALESCE` and `NULLIF`. `s.substr(1, 9).substr(0, 3)` took 97 kB of DuckDB SQL and takes
0.7 kB ([#6902](https://github.com/AlexanderNenninger/sverify/issues/6902)).
