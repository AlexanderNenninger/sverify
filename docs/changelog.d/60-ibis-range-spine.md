### Ibis: number and date spines from `ibis.range`

`ibis.range(…).unnest()` as a table is read now, where its bounds and its step are
constants: `ibis.range(10).unnest().name("i").as_table()`, or the days between two
timestamps with `ibis.interval(days=1)`. It lists at most 10,000 rows. Months step from
the value before, as in DuckDB: 31 January, 29 February, 29 March.
Arithmetic over the listed values, such as `+ 100`, a date plus a number of days or
`.year()`, runs only with `unverified=True`: it is not proved yet, as with SQL's `range`
([#5415](https://github.com/AlexanderNenninger/sverify/issues/5415),
[#60](https://github.com/AlexanderNenninger/sverify/issues/60)).
