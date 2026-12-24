## connect()


A new, empty connection whose plans run on [engine](io.Stored.md#sverify.io.Stored.engine).


Usage

``` python
connect(engine=None)
```


## Parameters


`engine: Engine | None = None`  
`"duckdb"` or `"polars"` (see [sverify.engines.ENGINES](engines.ENGINES.md#sverify.engines.ENGINES)). Default: the installed default engine ([ProfilePlugin.default](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.default): DuckDB).


## Returns


`Connection`  
A connection with no tables. Add them with

[Connection.create](engines.Connection.md#sverify.engines.Connection.create) or [Connection.put](engines.Connection.md#sverify.engines.Connection.put).


## Raises


`ValueError`  
[engine](io.Stored.md#sverify.io.Stored.engine) is unknown.
