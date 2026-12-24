## approx()


A postcondition that holds up to rounding: every comparison of a column


Usage

``` python
approx(
    cond,
    *,
    abs=None,
    rel=None,
    ulps=None,
)
```


with a number `k` in `cond` is relaxed by the tolerance, with the keywords of [within](within.md#sverify.within): the largest of [abs](types.Within.md#sverify.types.Within.abs), `rel · max(1, |k|)` and [ulps](types.Within.md#sverify.types.Within.ulps) units in the last place of `k`. With none of them, `rel=1e-6`. Each tolerance is named, as in [within](within.md#sverify.within): `approx(_.avg <= 100, rel=1e-4)`.

`_.avg <= 100` may fail by the last bits after `AVG` of doubles rounds; `approx(_.avg <= 100)` is `_.avg <= 100.0001`, which the checker proves from the error bounds of `docs/float-bounds.md` when the inputs have a row cap ([max_rows](max_rows.md#sverify.max_rows)), and which runs as that condition at run time. The default `rel = 1e-6` covers the error of a `SUM` or `AVG` over any cap up to `2³²` rows, about `n · 2⁻⁵³` relative to the values' bound. Comparisons combine with AND and OR; `BETWEEN` and `=` widen on both sides.


## Parameters


`cond: Any`  
An Ibis condition (`_.avg <= 100`) or a function of the table.

`abs: float | None = None`  
The absolute tolerance.

`rel: float | None = None`  
The relative tolerance, `1e-6` when no tolerance is given.

`ulps: int | None = None`  
The tolerance in units in the last place of `k`.


## Returns


`Approx`  
A condition for `ensures` (or [requires](ContractedTransform.md#sverify.ContractedTransform.requires)).


## Raises


`TypeError`  
`cond` is a SQL snippet.

`ValueError`  
A tolerance is negative or not finite.
