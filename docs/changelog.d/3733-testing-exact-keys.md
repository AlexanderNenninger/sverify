### `sverify.testing` checks keys exactly and meets every table condition

`assert_engines_agree` now fails when an engine's output has other columns
than the first engine's, and refuses a repeated engine. The test data's
`unique`, `references` and other table conditions compare doubles exactly, as
the engines do, so `1.0` and the next double are two keys
([#3733](https://github.com/AlexanderNenninger/sverify/issues/3733)).

`cases()` now meets `max_rows` and `non_overlapping`, and refuses a table
condition it cannot meet. It draws timestamps from minutes around 2024-01-01
as well, so a key's rows can follow one another
([#3734](https://github.com/AlexanderNenninger/sverify/issues/3734)).
