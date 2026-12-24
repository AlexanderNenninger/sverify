## testing.installed_engines()


The engines of [sverify.engines.ENGINES](engines.ENGINES.md#sverify.engines.ENGINES) that can run here: the


Usage

``` python
testing.installed_engines()
```


installed plugins' local engines whose modules import, such as DuckDB with the `duckdb` extra and Polars with `polars`.


## Returns


`tuple[str, …]`  
Engine names, in the order of [ENGINES](engines.ENGINES.md#sverify.engines.ENGINES).
