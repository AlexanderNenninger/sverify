### `transform.verify` takes its inputs by position or in `tables`

`ContractedTransform.verify(*inputs, tables=None, counterexamples=None)` takes inputs by
position or as one mapping by name, as `sv.verify` and `sv.sql` take theirs. An input given
by keyword raises a `TypeError` that names `tables=`. An input may be named
`counterexamples`, and the keyword stays the search budget. `verify()` with no input proves
the contract for the schemas the transform declares (`transform(schemas=)`), which is what
`sverify check` runs ([#4942](https://github.com/AlexanderNenninger/sverify/issues/4942)).
