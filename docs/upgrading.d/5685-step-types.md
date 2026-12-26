### Some conditions over an earlier step need an `ensures`

A pipeline of several transforms can stop with `VerificationError` where 0.12.1 proved it
([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). 0.12.1 took some bounds from
Ibis's type of an earlier step's column, which can be too small for the values. If the bound is
true, state it in the `ensures` of the step that computes the column:

| The later step | 0.12.1 took for granted | State in the earlier step |
| --- | --- | --- |
| `ensures=[_.v <= 100_000]` over `v = quantity * rate`, an `int8` and a decimal | `v` has the digits of the decimal | `ensures=[_.v <= 100_000]` |
| `v.sum()` or `v.mean()` over `v = x + d`, a double and a decimal | `v` is a decimal, so never infinite | `ensures=[_.v.between(0, 2e6)]` |

The earlier step proves the bound from its own `requires`, such as `_.rate.between(0, 1)`.
Arithmetic, casts and other aggregates over such a sum of a double and a decimal need the same
bound as `v.sum()`. Comparisons with a column, sums of decimals and arithmetic on integers need
no change.

A call also stops with `UnsupportedError` if its input is a plain Ibis expression that sverify can't
read, such as one with `t.s.hash()`, and that expression computes a decimal column. sverify can't
tell how many digits the column needs. Compute the decimal column in a `sv.transform` of its own
first, and add the hash to its result.

A decimal column that such an expression only reads doesn't stop the call: through filters, sorts,
samples, joins, group keys, `min`, `max`, and unions of decimals with the same number of places.
Any other operation on the column, such as `fill_null`, counts as computing it. Do it in the
`sv.transform` too, or leave the column out with `drop`.

A table that an earlier release stored may hold a row that breaks a condition this release
no longer proves, or a value that a checked run would have refused. The stored values are the
ones the query gives, so a node resumes as before and isn't computed again for this. To test a
condition on the table, count the rows that break it, for example
`SELECT count(*) FROM low WHERE NOT (p <= 0)`.

One kind of node is computed again once, at its first refresh, though its stored values are right:
one with arithmetic over a `CASE`, `greatest`, `least` or `UNION ALL` of two decimal types, or of
a decimal and an integer, such as `greatest(e, d) * greatest(e, d)`. Its plan now has the wider
type ([#5908](https://github.com/AlexanderNenninger/sverify/issues/5908)). Where a source no longer
returns some of the rows, the refresh stops with `SinkKept` and leaves the table as it is.
