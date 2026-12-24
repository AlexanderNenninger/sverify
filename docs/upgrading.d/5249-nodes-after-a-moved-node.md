A refresh can now stop where 0.12 replaced a sink without a message: if a node reads
a stored node that has moved to a new sink, and a stored row is missing from its new
result. It raises a `ValueError`, writes nothing, and names the ways on. Write that
node to a new sink too, and keep the old table until you have compared the two
([Move a node to a new sink](how-to-time-buckets.md#move-a-node-to-a-new-sink)). New
data that changed one of its rows stops it as well
([#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)).

If you upgrade from 0.11 and change a node on a `DeltaSink` in the same step, the stored
rows are compared with the new result, and the refresh stops if one is missing. That
holds for any change of the query and for a node that now reads a table in memory. To
avoid it, refresh the node once as it was, and change it afterwards. A query in SQL that
groups by a time bucket is compared also if you didn't change it: 0.11 recorded only a
digest of the plan, which can't tell it from one that you have just rewritten. It stops
only where a fix since 0.11 corrects one of its rows ([#5250](https://github.com/AlexanderNenninger/sverify/issues/5250),
[#5252](https://github.com/AlexanderNenninger/sverify/issues/5252)).
