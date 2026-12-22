### Incremental refreshes: fixes from the core review

- A source column named `__weight` is refused with a message; it used to fail inside the store with a duplicate field.
- A double column narrowed back to the pipeline's float must keep its value; Arrow rounded `0.1` or `1e300` without a word.
- A source whose columns were reordered refreshes; the snapshot diff raised.
- A first build of exact double sums refuses +inf and -inf in one group, as every update does.
- A frame or time bucket that reaches past the calendar's first or last day recomputes the view, where the refresh raised an `OverflowError`.
- A view that reads no column of its source (constants only) is maintained.
- `run_sharded` with a tolerance refuses a `HAVING` on a split double and a row with no bound, which it accepted.
- A refresh that fails after its commit is retried without applying the change twice, and a sink write conflict skips only where the other writer committed the same conditions over the same tables.

Part of [#4319](https://github.com/AlexanderNenninger/sverify/issues/4319).
