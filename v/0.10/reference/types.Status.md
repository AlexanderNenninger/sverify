## types.Status


Where each node of a group stands: returned by [Node.status](Node.status.md#sverify.Node.status) and


Usage

``` python
types.Status(nodes=list())
```


[Group.status](types.Group.md#sverify.types.Group.status). `str()` gives one line per node.


## Attributes


`nodes: list[NodeStatus]`  
One [NodeStatus](types.NodeStatus.md#sverify.types.NodeStatus) per node, in the order they were given.
