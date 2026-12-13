## io.Fact


What table metadata says about every row of a table, as a SQL


Usage

``` python
io.Fact(
    condition,
    source,
    rows=None,
)
```


condition, and where it comes from ("Delta constraint", "file stats <span class="citation" data-cites="v3">@v3</span>"). The metadata is trusted; facts only discharge preconditions through Lean (`contract_sound` on the table itself), never by name.


## Parameter Attributes


`condition: str`  
The condition, as SQL.

`source: str`  
Where it comes from, such as "Delta constraint" or "file stats <span class="citation" data-cites="v3">@v3</span>".

`rows: int | None = None`  
For a row-count fact, at most this many rows; its [condition](io.Fact.md#sverify.io.Fact.condition) is then `TRUE` (the record counts of a table format's files).
