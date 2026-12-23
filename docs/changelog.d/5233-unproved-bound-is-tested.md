### A postcondition that rests on an unproved error bound says `tested`

`Postcondition.robust_on` named DuckDB, Polars and Spark as proved for a postcondition such as
`AVG(CAST(d AS DOUBLE)) <= 101`, with `d` a decimal, though the report marks that column's error
bound as not proved. It names no engine there now. It is also asked engine by engine: a promise
on the sign of a variance or deviation names DuckDB and Polars, and no longer Spark, whose update
no theorem covers. Verdicts and routes are the same
([#5233](https://github.com/AlexanderNenninger/sverify/issues/5233)).
