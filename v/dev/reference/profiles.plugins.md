## profiles.plugins()


The installed engines, by name, sverify's own among them. An entry


Usage

``` python
profiles.plugins()
```


point that loads no [ProfilePlugin](profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin) warns and is skipped, and so does a record whose engine name is not lower case or whose local runtime has no [run](Report.run.md#sverify.Report.run). The mapping is read-only. An installed package's record replaces a built-in one of the same engine. An engine two installed records claim, or whose record does not load, warns here and raises [sverify.errors.PluginConflictError](errors.PluginConflictError.md#sverify.errors.PluginConflictError) wherever its name is used: neither record is registered (ruling 403, amendment B). So does a SQL dialect two engines read, wherever it is read (`sql_front_end`).
