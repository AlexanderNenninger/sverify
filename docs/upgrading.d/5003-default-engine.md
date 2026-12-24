A call that names no engine (`sv.connect()`, `Node.refresh()`, `sverify refresh`
without `--engine`) used to run on DuckDB. With DuckDB and Polars both
installed, such a call now raises an error that names them. The `polars` extra
installs both: `sverify[polars]` brings DuckDB with it. With DuckDB alone,
nothing changes. Set the engine once, to `duckdb` as before or to `polars`:

```bash
export SVERIFY_ENGINE=duckdb
```

Or name it in the call: `sv.connect("duckdb")`, `node.refresh(engine="duckdb")`
or `sverify refresh --engine duckdb`
([#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)).

If you maintain an engine plugin, drop `default=True` from its record:
`ProfilePlugin` has no `default` field, and `SVERIFY_ENGINE` names the default
engine. Then set `built_for=20`. `PLUGIN_API` is 20 and
`PLUGIN_API_OLDEST` is 20, so sverify skips a plugin built for 19, with a
`ProfilePluginWarning`
([#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)).
