## Node.to_pandas()


The node's state as a pandas DataFrame (needs `pandas`).


Usage

``` python
Node.to_pandas()
```


## Returns


`pandas.DataFrame`  
The node's rows as of the last refresh.


## Raises


`RuntimeError`  
The node has not been refreshed yet.
