### The SQL writer's refusals carry their `hint`

A refusal from the SQL writer (a value out of range, a malformed plan) sets `UnsupportedError.hint` to the fix that ends its message, as the lift's and the Ibis producer's refusals do; it was None ([#3891](https://github.com/AlexanderNenninger/sverify/issues/3891)).
