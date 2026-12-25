### A precondition on a widened sum no longer refuses good data

A precondition that adds, subtracts, multiplies or negates narrow integer columns at 64
bits, such as `t.a + t.b > 3_000_000_000` over `int32` columns, was checked at 32 bits. The
run stopped with a `PreconditionError` on data that met the condition, and under
`on_violation="quarantine"` the node held the batch
([#5559](https://github.com/AlexanderNenninger/sverify/issues/5559)). The margin check of a
threshold on a sum of doubles stopped the same way. Both now run at 64 bits. No stored rows
were wrong.
