## Node.to_polars()


The node's state as a Polars DataFrame (needs `polars`).


Usage

``` python
Node.to_polars()
```


## Returns


`polars.DataFrame`  
The node's rows as of the last refresh.


## Raises


`RuntimeError`  
The node has not been refreshed yet.
