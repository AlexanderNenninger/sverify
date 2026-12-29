## io.Snapshot


A table at one version, as a source hands it to a pipeline: what


Usage

``` python
io.Snapshot(
    *,
    version,
    table,
    facts,
)
```


[VersionedSource.snapshot](io.VersionedSource.md#sverify.io.VersionedSource.snapshot) returns.

Built by keyword: a versioned source of your own returns one.


## Attributes


`version: int`  
The version.

`table: pa.Table`  
The rows at that version.

`facts: list[Fact]`  
What the metadata says about every row ([sverify.contracts.Fact](io.Fact.md#sverify.io.Fact)), such as file statistics; empty if nothing is known.
