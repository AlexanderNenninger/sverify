### Known issue: a false condition on a computed decimal column can be proved

sverify can prove a false condition on a column that an earlier step computed from a decimal
([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). The next step's proof takes the
column with too few digits, before or after the decimal point. With `price` as `decimal(9,2)` and
`rate` as `decimal(4,2)`, let one transform compute `fee=t.price * t.rate`, and the next keep
`_.fee < 0.01` with `ensures=[_.fee <= 0]`. That is proved, and a fee of 0.0005 breaks it. A third
transform that requires the condition accepts it, and the row is stored without a message. The value that is
stored is right in the cases we tried, on DuckDB and Polars; the condition is what's false.

The same happens, whether or not the first step is stored, where the first step computes

- a product or a sum of two decimals (we haven't tried a difference; treat it the same);
- a decimal combined with a constant, an integer or a double, such as `price * 0.05` or `price + 1`;
- a sum or an average of decimals, or a maximum of products.

Put the steps into one transform, where the false condition isn't proved. Or cast the column in the
first step to a type that holds it: a sum with a double to `float64`, as in
`(t.x + t.price).cast("float64")`, and a product, as in
`(t.price * t.rate).cast("decimal(18, 4)")`, to a decimal with as many
decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each,
`decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). The example is proved by 0.9.0 to 0.12.1, too.
