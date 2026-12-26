### A split key held in two physical types is checked as one key

`run_sharded` checks that rows with equal split keys are on one shard. It now
compares keys by value in every physical type it accepts for a column. Three
pairs were taken as different keys before: an unsigned and a signed integer, a
fixed-size and a plain binary, and a UTC timestamp whose zone is spelled `UTC`
on one shard and `+00:00` on another. A key on two shards then went unnoticed: a
join lost its match, and a `DISTINCT` or `GROUP BY` returned the key twice. The
check of the `unique` columns stopped with an Arrow error on such a table and now
compares them as well
([#5688](https://github.com/AlexanderNenninger/sverify/issues/5688)).
