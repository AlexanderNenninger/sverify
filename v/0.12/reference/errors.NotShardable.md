## errors.NotShardable


The plan's result would depend on how the rows are split.


Usage

``` python
errors.NotShardable()
```


Raised by [split](engines.parts.Backend.md#sverify.engines.parts.Backend.split) and [sverify.engines.run_sharded](engines.run_sharded.md#sverify.engines.run_sharded), with the reason, for example a `SUM` of doubles or a window whose `PARTITION BY` does not contain the split key. Catch it as [sverify.errors.NotShardable](errors.NotShardable.md#sverify.errors.NotShardable); it is also a `ValueError`.
