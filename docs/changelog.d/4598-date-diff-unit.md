### `date_diff` with a computed unit is refused, not read as its first part

The SQL lift read `date_diff('m' || s, a, b)` as a count of minutes, the unit `'m'`, whatever `s` held. A unit other than a constant is now refused, as `date_trunc` already refused one ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
