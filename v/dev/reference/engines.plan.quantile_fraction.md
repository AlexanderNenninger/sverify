## engines.plan.quantile_fraction()


A quantile's fraction `q`, a decimal read exactly, as \`(numerator,


Usage

``` python
engines.plan.quantile_fraction(
    q,
    engine,
    err=ValueError,
    digits=18,
)
```


denominator)`in lowest terms, for an engine that finds the quantile's neighbours by integer arithmetic on`n·numerator`(Spark's`DECIMAL(38)`, Polars's`Int128`). Past`digits`decimals that product may leave them: refused with`err\`.
