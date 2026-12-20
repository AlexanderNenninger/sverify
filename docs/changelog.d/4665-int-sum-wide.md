### Refresh: an integer SUM past 64 bits holds the node on every engine

A view that keeps an integer `SUM` per group now multiplies and adds a batch's
values at 38 digits and narrows each group's sum back to `BIGINT`, so its
stored state is unchanged. A batch whose values pass 64 bits while the group's
sum fits now commits the right sum; before, DuckDB and Spark ended the refresh
in their own overflow errors, and Polars held the node. A group sum past 64
bits holds the node on DuckDB, Polars and Spark with the same text, "SUM
overflow; the batch breaks an assumed precondition, sum(x) fits 64 bits in
every group". Stores written before resume as they are
([#4665](https://github.com/AlexanderNenninger/sverify/issues/4665)).
