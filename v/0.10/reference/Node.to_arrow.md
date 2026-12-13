## Node.to_arrow()


The node's state as an Arrow table.


Usage

``` python
Node.to_arrow()
```


## Returns


`pa.Table`  
The node's rows as of the last refresh.


## Raises


`RuntimeError`  
The node has not been refreshed yet.
