## testing.assert_refresh()


Assert that refreshes on a plugin's engine give the rows of a full recompute.


Usage

``` python
testing.assert_refresh(engine)
```


An incremental pipeline trusts its engine's store to add each change to the state it keeps ([sverify.engines.Store.merge](engines.Store.md#sverify.engines.Store.merge)). This refreshes small pipelines on the engine, among them joins, totals per group and a `DISTINCT`, through one change after another: rows added and deleted, one of two equal rows deleted, an old row updated, and a table emptied and filled again, with NULL, NaN and -0.0 among the values. Once, it opens the pipeline again on its stored rows, as a restarted job does. After each change it compares the pipeline's rows with its plan run from scratch on the same engine.

It tests the store alone, without a proof or a route, so the plugin needs no manifest. Both sides run on one engine: a pass says nothing about the runner, which [assert_engines_agree](testing.assert_engines_agree.md#sverify.testing.assert_engines_agree) tests.


## Parameters


`engine: Any`  
The engine, as [Node.refresh](Node.refresh.md#sverify.Node.refresh) takes it: its name, or a session of it, such as a `SparkSession`. Its plugin is installed, or registered for a block with [sverify.engines.installed](engines.installed.md#sverify.engines.installed).


## Raises


`AssertionError`  
A refresh fails or gives other rows. The message names each such pipeline, the first change that went wrong, and the rows that the refresh lacks or has too many.

`sverify.errors.EngineMissingError`  
No installed package registers the engine.

`ValueError`  
The engine's plugin has no store.


## Examples

``` python
from sverify.testing import assert_refresh

assert_refresh("duckdb")
```
