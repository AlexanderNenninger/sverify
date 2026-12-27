### A missing guarantee is named beside a timestamp column

A node that requires a condition its input node doesn't guarantee raised
`TypeError: The truth value of Deferred objects is not defined`, if the input node's
result has a date or timestamp column. It raises `CompositionError` with the missing condition
again, and with `on_unproved="warn"` it builds with a warning
([#5910](https://github.com/AlexanderNenninger/sverify/issues/5910)).
