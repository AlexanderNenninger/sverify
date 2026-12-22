### `run_sharded` refuses an observation it cannot keep, and takes no `sharded=`

`run_sharded` returns a bag of rows and decides only `floats`. A `reproducible=` that asks for `rows="sequence"` or any other component off its default now raises, where it was ignored. The `sharded=` parameter is gone: the split tables are the keys of the shard mappings ([#4953](https://github.com/AlexanderNenninger/sverify/issues/4953), ruling 506).
