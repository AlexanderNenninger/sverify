## engines.plan.widen_tables()


[tables](types.Counterexample.md#sverify.types.Counterexample.tables) with each Arrow table read at the width the plan declares: a


Usage

``` python
engines.plan.widen_tables(
    plan,
    tables,
)
```


float32 column the plan declares double, and an integer column narrower than its declared type, are cast to the declared type, so no engine does the plan's arithmetic in the narrower type. Other inputs are returned as they are.
