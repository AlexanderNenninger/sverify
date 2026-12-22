### Polars reads more plans' types as the model does

On Polars:

- A decimal `%` with an integer literal now runs, because the literal counts its own digits (D79). A `FLOOR` remainder fits the declared type, and a scale-0 decimal divisor of up to 18 digits divides.
- A decimal division by zero gives NULL where it used to report an overflow.
- A negative `REPEAT` count gives `''`.
- A virtual table's empty or all-NULL column keeps its declared type, and its TIME values read as microseconds.
- A list of narrow integers widens to the plan's list of 64-bit integers.

([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))
