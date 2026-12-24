## io.Fact


What table metadata says about every row of a table, as a SQL


Usage

``` python
io.Fact(
    condition,
    source,
    rows=None,
    trusted=True,
    contradiction=None,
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

`trusted: bool = ``True`  
Whether the fact rests on the table's writers (its metadata), so a report marks what it proves [trusted](io.Fact.md#sverify.io.Fact.trusted) and `refresh(audit=True)` checks that on the data. False for a fact that holds by construction, such as a source's own filter, which its reader applies.

`contradiction: str | None = None`  
Set where the metadata contradicts itself, such as a NOT NULL column whose files count NULLs: the table then has no metadata facts, and every precondition is checked on the data (ruling 380). Its [condition](io.Fact.md#sverify.io.Fact.condition) is `TRUE`, and the text says why.
