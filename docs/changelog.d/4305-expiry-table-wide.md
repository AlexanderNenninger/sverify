### A node keeps every bucket where a whole-output guarantee rests on the source as a whole

A node that drops final time buckets keeps them in its sink after the source
expires their rows. The buckets kept need not meet a precondition about the
whole source together, such as `max_rows`, so a guarantee about the whole
output proved from one, such as `max_rows` of the rollup, could break. Such a
node now keeps every bucket and applies the source's deletes as they are, and
the retention report says why. `unique` on the bucket and guarantees about
each row keep retention
([#4305](https://github.com/AlexanderNenninger/sverify/issues/4305)).
