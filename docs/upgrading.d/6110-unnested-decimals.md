Arithmetic on an unnested decimal in Ibis (`t.unnest("a")`, then `u.a * u.a` or
`u.a + 1`) gives a decimal, where it gave a double. Compute a result again that
you kept from such a query, since its last digits can be wrong. To keep a
double column, cast the result: `(u.a * u.a).cast("float64")`. On an unnested
`float32`, `u.a * 0.1` and `u.a.sum()` are refused: cast it first, as in
`u.a.cast("float64").sum()`.
