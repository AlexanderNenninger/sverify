## types.Within


A tolerance on doubles ([within](within.md#sverify.within)): two values are equal when they


Usage

``` python
types.Within(
    abs=None,
    rel=None,
    ulps=None,
)
```


are within any one of the bounds given.


## Parameter Attributes


`abs: float | None = None`  
At most this far apart.

`rel: float | None = None`  
At most `rel · max(|x|, |y|)` apart.

`ulps: int | None = None`  
At most this many units in the last place apart.


## Methods

| Name | Description |
|----|----|
| [close()](#close) | Whether `x` and `y` are equal up to this tolerance. NaN equals |
| [refines()](#refines) | Every pair this tolerance accepts, `other` accepts: each bound |

------------------------------------------------------------------------


#### close()


Whether `x` and `y` are equal up to this tolerance. NaN equals


Usage

``` python
close(x, y)
```


NaN, and an infinity only itself.


------------------------------------------------------------------------


#### refines()


Every pair this tolerance accepts, `other` accepts: each bound


Usage

``` python
refines(other)
```


given here is given in `other` and at least as large there.
