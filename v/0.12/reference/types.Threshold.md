## types.Threshold


A check that lets some rows fail, stated by its strict condition (see


Usage

``` python
types.Threshold(
    cond,
    passes=(),
    fails=(),
)
```


[threshold](threshold.md#sverify.threshold)). `ensures` proves it by proving `cond`; [requires](ContractedTransform.md#sverify.ContractedTransform.requires) refuses it, since rows may break `cond`.


## Attributes


`cond: Any`  
The strict condition: what every row meets when none fails.

`passes: tuple[str, …]`  
The comparisons the tool's measure meets when the check passes.

`fails: tuple[str, …]`  
The comparisons the tool's measure meets when the check fails.
