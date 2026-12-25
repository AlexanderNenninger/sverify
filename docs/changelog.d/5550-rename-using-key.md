### DuckDB SQL: a `* RENAME` of the right side's `USING` key is refused

`SELECT * RENAME (u.a AS z) FROM t JOIN u USING (a)` gave a column `z`. DuckDB gives the key as `t.a`, passes over the `RENAME` and keeps the name `a`. The query is refused now: write `RENAME (a AS z)` ([#5550](https://github.com/AlexanderNenninger/sverify/issues/5550)).
