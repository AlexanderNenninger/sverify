### Counterexamples respect the preconditions and the portable semantics

A counterexample now meets every table condition of `requires`: `max_rows`,
`rows_per`, `non_overlapping` and `arrives_within`, where it could show two
rows under a cap of one (#4475, #4502). The search drops a candidate on which
the portable semantics raises, since `Rel.eval` gives such a row a value that
the portable semantics does not (#4441). It also reports no repeated key when
the key holds a double, because Lean prints doubles with six decimals and two
distinct keys can read alike, and a computed timestamp beyond year 9999 shows
as its count, labelled `<out of calendar: N µs>`, instead of stopping verification with an
`OverflowError`.
