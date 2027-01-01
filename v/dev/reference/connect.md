## connect()


A new, empty connection whose plans run on [engine](io.Stored.md#sverify.io.Stored.engine).


Usage

``` python
connect(engine=None)
```


## Parameters


`engine: Engine | None = None`  
`"duckdb"`, `"polars"`, or an installed engine from outside sverify whose runner is local ([sverify.engines.ENGINES](engines.ENGINES.md#sverify.engines.ENGINES) lists them). Default: the engine `SVERIFY_ENGINE` names, or else the only one installed.


## Returns


`Connection`  
A connection with no tables. Add them with

[Connection.create](engines.Connection.md#sverify.engines.Connection.create) or [Connection.put](engines.Connection.md#sverify.engines.Connection.put).


## Raises


`ValueError`  
[engine](io.Stored.md#sverify.io.Stored.engine) is unknown.
