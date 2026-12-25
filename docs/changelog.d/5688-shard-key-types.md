### A split key in two integer types is checked as one key

`run_sharded` checks that rows with equal split keys are on one shard. It now
compares a key held in two physical types: an unsigned integer on one shard and
a signed one on another, or a UTC timestamp whose zone is spelled `UTC` on one
and `+00:00` on the other. Before, such keys were taken as different, so a key
on two shards went unnoticed: a join lost its match, and a `DISTINCT` or
`GROUP BY` returned the key twice. The check of the `unique` columns stopped with an
Arrow error on such a table and now compares them as well
([#5688](https://github.com/AlexanderNenninger/sverify/issues/5688)).
