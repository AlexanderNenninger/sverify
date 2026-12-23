### Deduplication by `ROW_NUMBER()` is proved unique on Spark

Spark's `row_number()` is an INT, which sverify reads as a cast, and a cast hid
the key: `WHERE r = 1` over `row_number() OVER (PARTITION BY id …)` wasn't
proved unique in `id`. It now is, where a row cap on the inputs
(`sv.max_rows`) shows that the number fits the INT. The same holds for
`CAST(row_number() … AS INT)` on DuckDB
([#5299](https://github.com/AlexanderNenninger/sverify/issues/5299)).
