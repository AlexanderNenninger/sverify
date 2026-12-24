## Node.versions


The version of every source the node's state reflects, by name,


`Node.versions: dict[str, int]`


such as `{"paid": 3}`. A stage reads the sources and stored nodes directly upstream, so these are their versions.


## Raises


`RuntimeError`  
The node has not been refreshed yet.
