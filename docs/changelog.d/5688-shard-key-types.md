### Known issue: `run_sharded` can miss a split key that is on two shards

`run_sharded` refuses data where rows with equal split keys (`keys=`) are on two shards. Since 0.9.0 it
misses this if the shards hold the key in different physical types
([#5688](https://github.com/AlexanderNenninger/sverify/issues/5688)):

- an unsigned integer on one shard and a signed one on another;
- a fixed-size binary and a plain one;
- a UTC timestamp whose zone is spelled `UTC` on one and `+00:00` on another.

A proved result can then be wrong: a join loses matches, `NOT EXISTS` keeps rows it should drop, and
`DISTINCT` or `GROUP BY` returns a key twice. Data that is split by its key as stated isn't affected.

Cast the split key to one Arrow type in every table of every shard, for example `int64`. The check then
refuses such data.
