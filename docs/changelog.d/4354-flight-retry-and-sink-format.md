### A failed Flight read keeps its deletes, and sink records need a real format

- A `FlightSource` read that fails (for example, a batch that does not fit the source's schema) no longer loses the batches the log dropped. The next read deletes them, so their rows don't stay.
- A sink's contract record whose `format` is a Boolean, a fraction or below 1 is refused, as the Substrait reader already refuses it.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))
