### The Snowflake runner refuses nanosecond timestamp inputs

The runner loaded a naive nanosecond timestamp column as `TIMESTAMP_NTZ(6)`,
so values one nanosecond apart became equal. It now raises `TypeError` for the
column, also inside a list
([#4358](https://github.com/AlexanderNenninger/sverify/issues/4358)).
