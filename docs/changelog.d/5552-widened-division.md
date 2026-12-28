### A division widened by a cast to BIGINT runs at 64 bits

`max(a::BIGINT // b)` over `INTEGER` columns was proved and then checked against the
columns' own width when it ran, so it went wrong for `-2147483648 // -1`. DuckDB and Spark
stopped with `CAST to a 32-bit integer out of range`, and Polars returned another value
without a message. It now gives 2147483648, as do the same division in a group key or a
window, and Ibis's `//`. A division without a cast still stops past its columns' width.
`Report.to_substrait()` now exports the widened one at 64 bits too
([#6142](https://github.com/AlexanderNenninger/sverify/issues/6142)): export stored plans again.

A stored table of such a query is computed again at its first refresh: see
[Upgrading](upgrading.md#what-the-first-refresh-does)
([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).

Ibis's `x + x` over a sum that a cast widened, as in `max(a::BIGINT + b::BIGINT)`, is no longer refused as 32-bit arithmetic
([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)).
