## testing.assert_store()


Assert that a plugin's store groups, matches and reads rows as sverify's


Usage

``` python
testing.assert_store(store)
```


model does.

An incremental pipeline trusts its engine's store to compare rows as the model does: NaN equals NaN, -0.0 equals 0.0, NULLs are equal, and lists and structs compare by element. This runs the store's operations on small tables of such rows: the nine a store must implement beside [merge](engines.Store.md#sverify.engines.Store.merge), [with_keys](engines.Store.md#sverify.engines.Store.with_keys), [without_keys](engines.Store.md#sverify.engines.Store.without_keys), and [read](odcs.read.md#sverify.odcs.read) where the store has one, on Parquet files with deleted rows, renamed columns and partition values. [content_digest](engines.Store.md#sverify.engines.Store.content_digest) and [filter_rows](engines.Store.md#sverify.engines.Store.filter_rows) are checked where they give an answer. It doesn't run [merge](engines.Store.md#sverify.engines.Store.merge): [assert_refresh](testing.assert_refresh.md#sverify.testing.assert_refresh) does.


## Parameters


`store: type[Store[Any]]`  
The class a plugin names ([sverify.engines.EnginePlugin.store](engines.EnginePlugin.md#sverify.engines.EnginePlugin.store)).


## Raises


`AssertionError`  
An operation fails or gives other rows. The message lists every such operation, with the rows it gave.


## Examples

``` python
from sverify_duckdb import PLUGIN
from sverify.testing import assert_store

assert_store(PLUGIN.store)
```
