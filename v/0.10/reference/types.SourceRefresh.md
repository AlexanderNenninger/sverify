## types.SourceRefresh


What one refresh read from one source: the versions it went from


Usage

``` python
types.SourceRefresh(
    table,
    start,
    end,
    mode,
    detail="",
    inserts=0,
    deletes=0,
    schema="",
    held=""
)
```


and to, how it got the change, and how many rows it inserts and deletes. `str()` gives one line.


## Parameter Attributes


`table: str`  
The source's name in the plans that read it.

`start: int`  
The version the refresh started from.

`end: int`  
The version it reached; [start](types.SourceRefresh.md#sverify.types.SourceRefresh.start) when nothing is new.

`mode: Literal[``"unchanged", `<span class="st">`"change_feed"``, ``"snapshot_diff"``, ``"recomputed"``]`</span>  
How the change was found: no new version, the source's change feed, the difference of two snapshots, or a recompute from scratch.

`detail: str = ``""`  
Why, in words: what the change rests on, or why it was recomputed.

`inserts: int = ``0`  
The rows the change inserts.

`deletes: int = ``0`  
The rows the change deletes.

`schema: str = ``""`  
How the source's schema changed in this batch (`SchemaChange`), or "".

`held: str = ``""`  
How the pipeline holds the source's rows, and what its deletes rest on (rulings 325 V4, 328 P2): read in place at a version, read as a version's files, or a copy kept, with the reason.


## Methods

| Name | Description |
|----|----|
| [span()](#span) | The versions, as "orders@v3→v5" ("orders@v5" if unchanged). |

------------------------------------------------------------------------


#### span()


The versions, as "orders@v3→v5" ("orders@v5" if unchanged).


Usage

``` python
span()
```
