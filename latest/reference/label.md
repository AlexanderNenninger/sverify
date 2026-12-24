## label()


The text `cond` is named by, also its key in `ConditionError.errors`.


Usage

``` python
label(cond)
```


A SQL string is its own label. A [key](key.md#sverify.key) and a [threshold](threshold.md#sverify.threshold) stand for the conditions `expand_keys` makes of them, and a report names those: the [unique](unique.md#sverify.unique) and `IS NOT NULL` conditions of a key, the strict condition of a threshold.
