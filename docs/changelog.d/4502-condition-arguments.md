### Conditions refuse arguments they cannot honour

`sv.approx` refuses a tolerance that is NaN or infinite, as `sv.within` does.
`sv.references(to=...)` takes a column of a named table, a list of them, or a
`(table, column or columns)` pair, and raises `TypeError` for anything else:
`to="ab"` used to read as table `a`, column `b`, and a triple raised
`ValueError`. The refusal for a column a condition names but the table lacks
now names that condition (`rows_per()`, `references()`, `non_overlapping()`),
where it always said `unique()` ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
