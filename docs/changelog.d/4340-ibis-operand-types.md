### Ibis: mixed operands compute as Ibis's SQL computes them

The Ibis producer compares a date with a timestamp as timestamps and a decimal
with a double as doubles, whichever side each is on ([#4340](https://github.com/AlexanderNenninger/sverify/issues/4340),
[#4341](https://github.com/AlexanderNenninger/sverify/issues/4341)). `nullif` of two decimals compares at their common scale ([#4343](https://github.com/AlexanderNenninger/sverify/issues/4343)).
`clip()` with a bound of a wider type or a larger decimal scale, a CASE of a
date and a timestamp that Ibis types a date, and `nullif` of a date and a
timestamp are refused ([#4344](https://github.com/AlexanderNenninger/sverify/issues/4344), [#4340](https://github.com/AlexanderNenninger/sverify/issues/4340)).
