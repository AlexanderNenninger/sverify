## types.Discharged


How a precondition on a table was established: proved from its


Usage

``` python
types.Discharged(
    table,
    condition,
    source,
    inferred=False,
)
```


`SCHEMA`, proved from facts of one metadata source, or `ON_DATA`.


## Parameter Attributes


`table: str`  
The table the precondition is on.

`condition: str`  
The precondition, as SQL.

`source: str`  
How it was established: `"schema"`, the metadata source (such as "file stats <span class="citation" data-cites="v3">@v3</span>"), or `"checked on data"`.

`inferred: bool = ``False`  
The condition is a bound inferred to rule out overflow (#244).
