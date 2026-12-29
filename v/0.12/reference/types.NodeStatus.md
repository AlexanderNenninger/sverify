## types.NodeStatus


Where one node stands; see [Node.status](Node.status.md#sverify.Node.status). `str()` gives one line,


Usage

``` python
types.NodeStatus(
    node,
    versions,
    stored=None,
    recomputed=None,
    touched=None,
    framed=False,
    mode=None
)
```


such as "doubled: paid@v3; stored in lake/doubled".


## Parameter Attributes


`node: str`  
The node's name.

`versions: dict[str, int] | None`  
The version of every source the node's state reflects (as [Node.versions](Node.versions.md#sverify.Node.versions)), or None if it has not been refreshed in this process.

`stored: str | None = None`  
The table the node is stored in (a Delta URI or an Iceberg identifier), or None if it is not stored.

`recomputed: str | None = None`  
Why the node is recomputed on every refresh instead of maintained, or None if it is maintained from changes (or not refreshed yet).

`touched: str | None = None`  
Why the node has no delta rules, when it is maintained by recomputing only the groups each batch touches (an aggregate, or a window's partitions or frames).

`framed: bool = ``False`  
The node recomputes window rows near the change, by their frames (touched frames).

`mode: str | None = None`  
How a batch changes the node: "delta rules", "state per group", "touched groups", "touched frames" or "recompute and diff"; None if it has not been refreshed in this process. [recomputed](types.NodeStatus.md#sverify.types.NodeStatus.recomputed) or [touched](types.NodeStatus.md#sverify.types.NodeStatus.touched) say why where it is not "delta rules" or "state per group".
