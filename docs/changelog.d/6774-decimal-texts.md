### The text of a decimal that Ibis's SQL computes at another type is refused

`t.d.sign().cast("string")` of a `decimal(5, 2)` was `'1.00'` in a proved report, and `'1'` in Ibis's own SQL on DuckDB
([#6774](https://github.com/AlexanderNenninger/sverify/issues/6774)). The texts of a `mean`, of a decimal combined with a
`Decimal` constant, such as `t.d + Decimal("0.5")`, and of a `clip` to a bound with more decimal places differed too.
sverify now refuses them. Cast the number to a decimal type first: `t.d.sign().cast("decimal(4, 1)").cast("string")`.
