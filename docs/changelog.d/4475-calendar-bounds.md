### Timestamps outside the calendar are caught in nested columns and composed inputs

Dates and timestamps outside 0001–9999 are now caught in two more places
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- `Connection.put` refuses a date or timestamp outside 0001–9999 inside a list
  or a struct, as it does in a plain column.
- A transform that reads another's result no longer takes its computed dates
  and timestamps to lie in that range. The producing transform has to prove
  it, or `on_unproved="check"` checks it on the data.
  A composition that was proved can now ask for that bound or check.
- A transform that reads a computed date or timestamp inside a list or a
  struct from another's result is refused with a `CompositionError`, since
  sverify cannot yet state the range of nested values. A list or struct
  column passed through as it was read composes as before.
