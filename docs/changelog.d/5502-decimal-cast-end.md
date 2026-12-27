### A double cast to a wide decimal raises where DuckDB does

`CAST(x AS DECIMAL(38, 10))` with `x` up to and including `1e28` was `proved`, and DuckDB stops at `1e28` ([#5502](https://github.com/AlexanderNenninger/sverify/issues/5502)). DuckDB compares the cast's result with 10^38 as a double, and the double nearest 10^38 is a little smaller than 10^38. The same held at the precisions 23, 24, 28, 29, 31, 33, 34, 35 and 37, for one value and its negative.

- The portable semantics now raises there too, so a bound has to stay below the edge: `x < 1e28`, or `x <= 9.999999999999997e27`.
- A double cast that may not fit is one error, "cast out of range". It was listed a second time as "overflow".
- The error's hint proposes a bound that fits the decimal type.
