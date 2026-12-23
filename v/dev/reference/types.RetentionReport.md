## types.RetentionReport


What retention did to one node in a refresh: `str()` gives one line.


Usage

``` python
types.RetentionReport(
    node,
    column,
    open,
    retired,
    bound,
    watermark,
    rows=0,
    waiting=None,
    off=None,
    unchecked_since=None,
    _rounded=False
)
```


## Parameter Attributes


`node: str`  
The node's name.

`column: str`  
Its bucket column.

`open: int`  
Buckets in the state after the refresh.

`retired: int`  
Buckets dropped from the state in this refresh (they stay in the sink).

`bound: int`  
At most this many buckets are open: `⌈lateness / width⌉ + 1`.

`watermark: Any`  
The largest time seen minus the lateness; None before the first row.

`rows: int = ``0`  
Rows the view holds after the refresh: its state, and its state per group where it keeps one (a sum or count by bucket).

`waiting: str | None = None`  
Why final buckets were kept this time (a sink has not written them).

`off: str | None = None`  
Why the node keeps every bucket, if it does.

`unchecked_since: str | None = None`  
The release that computed the rows the sink keeps, where the node resumed on them and they weren't checked against later fixes.

`_rounded: bool = ``False`  
The node adds doubles up, which those rows may hold rounded (#5207).
