### Test a store's refreshes with `assert_refresh`

`sverify.testing.assert_refresh(engine)` refreshes small pipelines on a plugin's engine through inserts, deletes, updates and a restart, and compares each with a full recompute ([#6903](https://github.com/AlexanderNenninger/sverify/issues/6903)). The plugin needs no manifest. Its error names the pipeline, the change that went wrong and the rows. `assert_store` runs no `merge`, so a store that forgot deleted rows passed it. [Build an engine plugin](build-an-engine-plugin.md) shows both.
