## engines.plugins()


The installed engines, by name, sverify's own among them. An entry


Usage

``` python
engines.plugins()
```


point that loads no [EnginePlugin](engines.EnginePlugin.md#sverify.engines.EnginePlugin) warns and is skipped, and so does a record with a field of another type than its annotation says, whose engine name is not lower case or not the entry point's, or whose store leaves an operation out. The first use of an engine checks the names its record states, and one sverify does not know raises [sverify.errors.PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) wherever the engine is used (#5002). A use by name checks (`plugins()[e]`, `.get`); iterating the mapping does not, so a lookup by name comes before a record is trusted. The mapping is read-only. An installed package's record replaces the one in sverify's metadata, Substrait's. An engine two installed records claim, or whose record does not load, warns here and raises [sverify.errors.PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) wherever its name is used: neither record is registered (ruling 403, amendment B). So does a SQL dialect two engines read, wherever it is read.
