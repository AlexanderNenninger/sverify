### Four ways a contract could be proved under the wrong assumptions

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- An Ibis table named `sverify_context` is refused, as `tables=` already
  refused it. Before, the report left out the preconditions the proof assumed
  of it.
- A condition written as a function keeps every column in the plans. Before,
  a struct column no one named was left out, so `u[2]` read another column.
- `unique("a, b")` of one column no longer counts as `unique("a", "b")` when a
  transform's guarantee is matched to the next one's precondition.
- A decorated transform called again with a cast to another timestamp
  precision proves its own plan. Before, it reused the report of the first
  call, whose Ibis SQL is the same.
