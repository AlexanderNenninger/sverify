## engines.installed()


Register `records` as installed engines until the block ends, as an


Usage

``` python
engines.installed(*records)
```


installed package's entry points register them: a notebook trying a plugin, or a plugin's own tests.

Inside the block the records count as installed: they are checked and may conflict as an installed package's are, so a record can't stand in for DuckDB where `sverify-duckdb` is installed. The engine lists are refreshed, so [sverify.engines.ENGINES](engines.ENGINES.md#sverify.engines.ENGINES) and [sverify.sql.DIALECTS](sql.DIALECTS.md#sverify.sql.DIALECTS) name a record's engine while the block runs.

    with engines.installed(PLUGIN):
        sv.connect("toysql")
