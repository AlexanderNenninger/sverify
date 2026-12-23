A postcondition on the sign of a double computed from a `SUM`, `AVG` or variance runs only where
its operands give it the sign on the engines too: `0.1 - AVG(x) >= 0` with `x` at most 0.1 is
proved of the exact mean, and the route to an engine now refuses it, since the engine's mean may
round above 0.1. `total * 2 >= 0` runs as before. Put `sv.approx` on the postcondition, or
aggregate decimals, whose mean and sum are exact.
