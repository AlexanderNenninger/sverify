### Ibis: mixed operands compute as Ibis's SQL computes them

The Ibis producer compares a date with a timestamp as timestamps and a decimal
with a double as doubles, whichever side each is on ([#4340](https://github.com/AlexanderNenninger/sverify/issues/4340),
[#4341](https://github.com/AlexanderNenninger/sverify/issues/4341)). Integer arithmetic runs at DuckDB's width, so
`int8_col + 100` raises where Ibis on DuckDB overflows ([#4342](https://github.com/AlexanderNenninger/sverify/issues/4342)).
`nullif` of two decimals compares at their common scale ([#4343](https://github.com/AlexanderNenninger/sverify/issues/4343)).
`clip()` with a bound of another type, and a CASE of a date and a timestamp
that Ibis types a date, are refused ([#4344](https://github.com/AlexanderNenninger/sverify/issues/4344), [#4340](https://github.com/AlexanderNenninger/sverify/issues/4340)).
