## types.Counterexample


Input tables that meet the preconditions, and the transformation's


Usage

``` python
types.Counterexample(
    tables,
    output,
    columns,
    types=dict(),
)
```


output on them (`Rel.eval`), which violates the postcondition.


## Parameter Attributes


`tables: dict[str, list[tuple]]`  
The rows of each input table.

`output: list[tuple]`  
The transformation's output rows on them.

`columns: dict[str, list[str]]`  
Column names of each input table, and of the output under `""`.

`types: dict[str, dict[str, str]] = dict()`  
The types of the context's columns (`sverify_context`), by table: its one row reads as values, a parameter's as `param1 (int64) = 5`.
