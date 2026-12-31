### Texts of some decimals need a cast

`verify` refuses the text of an Ibis `sign` or `mean` of a decimal, of a decimal combined with a `Decimal` constant, and
of a `clip` to a bound with more decimal places than the column. Cast the number to a decimal type before the cast to
`"string"`, such as `t.d.mean().cast("decimal(14, 6)").cast("string")`
([#6774](https://github.com/AlexanderNenninger/sverify/issues/6774)).
