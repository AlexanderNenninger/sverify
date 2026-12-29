## errors.ConditionFailure


One condition [verify](verify.md#sverify.verify) cannot read (`ConditionError.failures`), by


Usage

``` python
errors.ConditionFailure(
    side,
    table,
    position,
    label,
    error,
)
```


where it is: its side, its table and its position there, as the caller gave them. [sverify.errors.ConditionFailure](errors.ConditionFailure.md#sverify.errors.ConditionFailure).


## Parameter Attributes


`side: Literal[``"requires", `<span class="st">`"ensures"``]`</span>  
Whether it is a precondition or a postcondition.

`table: str | None`  
The input table of a precondition; None for a postcondition.

`position: int`  
Its index in the list it was given in: `requires[table]`, or `ensures`. A key (`sv.key`) is one entry, whichever of its conditions fails.

`label: str`  
Its label, as `str(condition)` and the report name it.

`error: UnsupportedError`  
Why sverify cannot read it; its message says why.


## Attributes

| Name | Description |
|----|----|
| [where](#where) | The side and the table, in words: `requires on orders`, `ensures`. |

------------------------------------------------------------------------


#### where


The side and the table, in words: `requires on orders`, `ensures`.


`where: str`
