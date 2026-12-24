### `to_sql` writes the same text for a window in every process

A window query whose function repeats a window aggregate (a rolling mean, an
integer `SUM`'s overflow guard) numbered its bound columns in an order that
depended on Python's hash seed, so one plan gave another text in each process.
The SQL meant the same. The numbering now follows the order of appearance
([#5460](https://github.com/AlexanderNenninger/sverify/issues/5460)).
