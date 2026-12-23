A refresh can now stop where 0.12 replaced a sink without a message: if a node reads
a stored node that has moved to a new sink, and a stored row is missing from its new
result. It raises a `ValueError`, writes nothing, and names the ways on. Write that
node to a new sink too, and keep the old table until you have compared the two
([Move a node to a new sink](how-to-time-buckets.md#move-a-node-to-a-new-sink)). New
data that changed one of its rows stops it as well
([#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)).

If you upgrade from 0.11 and change a node in the same step, more changes are compared
than under 0.12: a node without its `arrives_within` whose query you rewrote in SQL or
with a join, and a node that now reads a table in memory. Each stops if a stored row is
missing ([#5250](https://github.com/AlexanderNenninger/sverify/issues/5250),
[#5252](https://github.com/AlexanderNenninger/sverify/issues/5252)).
