### Rounding a decimal combined with a double gives the decimal that Ibis gives

`round`, `floor` and `ceil` of a decimal plus a double, such as `(t.d + t.f).round(2)`, are a decimal in Ibis's SQL, and
sverify computed a double. A filter on the result, such as `(t.d + t.f).round(2) * 3 * 10 == 3`, could keep other rows
than Ibis in a proved report ([#6753](https://github.com/AlexanderNenninger/sverify/issues/6753)). The same held for a
rounded `sqrt`, logarithm or other function of a decimal, for a rounded `sum`, `mean`, `std` or `var` over such values,
and for a cast to the decimal type that Ibis already gave the value but for its nullability. sverify now computes the
decimal on every engine. On Spark, this needs a decimal of at most 18 digits. A list of such values, as `collect()`
builds, is refused, since Ibis takes its elements for decimals: collect `(t.d + t.f).cast("float64")`. `pivot_longer`
casts them to the decimal, as Ibis's SQL does.

`pivot_longer` rounds the values to the decimal type that Ibis gives the column, as Ibis's SQL does. A product, such as
`t.d * t.d` of a `decimal(5, 2)`, was 1.5625 where Ibis gives 1.56, in a proved report
([#6782](https://github.com/AlexanderNenninger/sverify/issues/6782)). To keep its places, cast it to a wider decimal first.
