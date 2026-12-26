### Two refusals before the run, where the engine refused at it

- A table column whose type an engine's SQL dialect refuses is refused before anything runs, and the message names the column.
  Before, only timestamps in nanoseconds were ([#5668](https://github.com/AlexanderNenninger/sverify/issues/5668)). A column that
  the query never reads is no reason to refuse it, and a decimal column is still read where the dialect computes no decimals.
  A dialect that reads a type it doesn't write says so in `Dialect.read_kind`, as Snowflake's does for lists.
- An engine plugin can refuse a window function over one kind of frame alone: a key of `EnginePlugin.refuses` can be a pair, as
  `("nth_value", "RANGE offset")` ([#5669](https://github.com/AlexanderNenninger/sverify/issues/5669)). Plugins without one need
  no change.
