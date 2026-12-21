### Snowflake's function rows cite the theorems that prove them

Snowflake's overflow, division, domain-error, NaN-equality, string and
`float_to_int` rows are now reported as proved, by `Rel.snowflake_sound`,
`Rel.snowflake_sound_or_raises` or `Lowering.snowflake_refuses`. Decimal rows
and the double functions the lowering doesn't cover have rows of their own,
still tested ([#3854](https://github.com/AlexanderNenninger/sverify/issues/3854)).
