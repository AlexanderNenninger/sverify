### Nanoseconds in a Delta table

A `DeltaSink` cut a nanosecond timestamp to microseconds without a word when a query added the column to an existing table, and stored it in full in a new table, which the next refresh couldn't read ([#5512](https://github.com/AlexanderNenninger/sverify/issues/5512)). It now stores microseconds in both cases, where every value fits exactly. Otherwise the refresh stops with a `ValueError` and writes nothing. Cast such a column to microseconds before sverify reads it, since a query can't.
