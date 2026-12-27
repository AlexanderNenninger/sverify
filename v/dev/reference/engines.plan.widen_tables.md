## engines.plan.widen_tables()


[tables](types.Counterexample.md#sverify.types.Counterexample.tables) with each Arrow table read at the width the plan declares: a


Usage

``` python
engines.plan.widen_tables(
    plan,
    tables,
)
```


float32, integer or decimal column narrower than its declared type is cast to that type, also as the elements of a list or the fields of a struct, so no engine does the plan's arithmetic in the narrower type. Other inputs are returned as they are.
