### Split keys compare by value across string, binary and decimal types

`run_sharded` checks that rows with equal split keys share a shard. Shards that
held one key column in two types the schema check accepts alike, such as
`string` and `large_string`, or `decimal(5,2)` and `decimal(12,2)`, had their
keys compared by type as well. An equal key on two shards then went
unnoticed, and a keyed `DISTINCT` could return it twice. `check_unique` raised
an Arrow schema error on such pieces
([#4309](https://github.com/AlexanderNenninger/sverify/issues/4309)).
