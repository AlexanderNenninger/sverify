### Written SQL keeps decimal remainders exact and the overflow check without guards

- A decimal `%` by an integer literal is now written with the literal as a decimal of its own digits. DuckDB computed `DECIMAL % BIGINT` in DOUBLE, and lost digits.
- SQL written with guards off now keeps the overflow-to-infinity check that `finite` asks for.
- NTILE of more than 2,147,483,647 buckets is refused only on Spark, whose NTILE takes an INT.

([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))
