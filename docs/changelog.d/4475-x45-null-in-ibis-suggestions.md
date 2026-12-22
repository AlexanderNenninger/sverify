### An inferred bound on a nullable column reads in Ibis as it does in SQL

On a column that may be NULL, sverify's inferred preconditions let NULL pass in SQL
(`"qty" IS NULL OR "qty" <> 0`), but the Ibis text of a report, a hint or a
`PreconditionError` read `(_.qty != 0)`. Pasted into `requires=`, that form rejects
the NULL rows the SQL form allows. The text now carries the NULL branch for every
kind of suggestion on a nullable column (comparisons, `!=`, text facts and
ranges): `_.qty.isnull() | (_.qty != 0)`. What sverify checks and proves is
unchanged; `Needed.label`, `Needed.code` and the messages that quote them show the new
text ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
