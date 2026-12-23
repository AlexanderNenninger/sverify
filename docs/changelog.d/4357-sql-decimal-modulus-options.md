### SQL refuses a decimal remainder with FLOOR or NULL-on-zero

The SQL writers wrote a decimal `modulus` as the truncated remainder with an
error on a zero divisor, whatever `division_type` and `on_division_by_zero`
the plan asked for: `-7 % 3` with `FLOOR` gave `-1` where `2` was meant. They
now refuse these options on a decimal remainder
([#4357](https://github.com/AlexanderNenninger/sverify/issues/4357)).
