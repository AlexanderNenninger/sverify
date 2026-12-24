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
| [moves()](#moves) | Whether the tolerance moves a bound of the condition over a table of |
| [slack()](#slack) | How far a comparison with `k` moves: the largest of [abs](types.Within.md#sverify.types.Within.abs), |

------------------------------------------------------------------------


#### moves()


Whether the tolerance moves a bound of the condition over a table of


Usage

``` python
moves(schema)
```


[schema](Node.schema.md#sverify.Node.schema). A zero tolerance, or one below the doubles' spacing at each number, leaves an exact comparison, which the routes treat as one (#4475 X12); so does a condition it cannot read.


------------------------------------------------------------------------


#### slack()


How far a comparison with `k` moves: the largest of [abs](types.Within.md#sverify.types.Within.abs),


Usage

``` python
slack(k)
```


`rel · max(1, |k|)` and [ulps](types.Within.md#sverify.types.Within.ulps) units in the last place of `k`. In doubles for a double `k`, else exact, from the tolerances as written.
