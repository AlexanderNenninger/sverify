### A list cast narrows each element, and a date plus a day count runs

A cast of `array<int64>` to `array<int8>` kept elements out of range, such as
300, where DuckDB raises. Each element now narrows as the scalar cast does
([#4382](https://github.com/AlexanderNenninger/sverify/issues/4382)).

For `d + n.as_interval("D")`, the precondition sverify inferred left `n` only
the value 0, so a run refused rows such as `n = 2`. The inferred precondition
now admits them ([#4383](https://github.com/AlexanderNenninger/sverify/issues/4383)).
