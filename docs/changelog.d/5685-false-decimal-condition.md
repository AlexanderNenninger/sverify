### Known issue: a false condition on a computed decimal column can be proved

sverify can prove a false condition on a column that an earlier step computed from a decimal
([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). The next step's proof takes the
column with too few digits, before or after the decimal point. With `price` as `decimal(9,2)` and
`rate` as `decimal(4,2)`, let one transform compute `fee=t.price * t.rate`, and the next keep
`_.fee < 0.01` with `ensures=[_.fee <= 0]`. That is proved, and a fee of 0.0005 breaks it. A third
transform that requires the condition accepts it, and the row is stored without a message.

The same happens, whether or not the first step is stored, where the first step computes

- a product or a sum of two decimals (we haven't tried a difference; treat it the same);
- a decimal combined with an integer or a double;
- an average, or a sum or maximum of products.

Cast the column in the first step to a type that holds it, such as
`(t.price * t.rate).cast("decimal(18,4)")`, or to `float64` where a double is involved: the false
condition is then not proved. The example is proved by 0.9.0 to 0.12.1, too.
