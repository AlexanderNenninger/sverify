### A cast of a `SUM` to its own type asks for no precondition

With `s` the sum of a `DECIMAL(38, 0)` column, `CAST(s AS DECIMAL(38, 0))` was unproved and asked for values of 0 or more,
though the check of the `SUM` at run time covers the cast. It is now proved with that check, like the `SUM` alone
([#6964](https://github.com/AlexanderNenninger/sverify/issues/6964)).
