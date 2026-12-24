## types.Approx


A condition relaxed by a tolerance (see [approx](approx.md#sverify.approx)).


Usage

``` python
types.Approx(
    cond,
    rel=1e-06,
    abs=None,
    ulps=None,
)
```


## Attributes


`cond: Any`  
The condition, an Ibis expression or a function of the table.

`rel: float | None`  
The relative tolerance, or None.

`abs: float | None`  
The absolute tolerance, or None.

`ulps: int | None`  
The tolerance in units in the last place, or None.


## Methods

| Name | Description |
|----|----|
| [slack()](#slack) | How far a comparison with `k` moves: the largest of [abs](types.Within.md#sverify.types.Within.abs), |

------------------------------------------------------------------------


#### slack()


How far a comparison with `k` moves: the largest of [abs](types.Within.md#sverify.types.Within.abs),


Usage

``` python
slack(k)
```


`rel · max(1, |k|)` and [ulps](types.Within.md#sverify.types.Within.ulps) units in the last place of `k`.
