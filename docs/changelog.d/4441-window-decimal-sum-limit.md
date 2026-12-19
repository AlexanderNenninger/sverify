### The report names the 64-bit limit on a window's decimal `SUM`

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- sverify checks a window's decimal `SUM` at 64 bits of its unscaled value,
  where an aggregate's is checked at `DECIMAL(min(38, p + 10), s)`. The report
  and its hint now say so, with the running total refused at the column's
  scale, and [the SUM overflow section](../portable-semantics.md#sum-overflow)
  states the limit. Until #4441's W9 lands, a high scale makes it reachable:
  at scale 10 a running total past about 9.2e8 is refused.
