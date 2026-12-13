### An as-of join with a tolerance runs in a proved form

Polars runs an `asof_join` with a tolerance as its own as-of join, and Spark
as its union and window, then the tolerance's condition on each matched pair. Lean now proves that this
form returns only results the plan allows (`Rel.tolerateSites_refines`), so
the step is out of the trusted base ([#3833](https://github.com/AlexanderNenninger/sverify/issues/3833)).
The writers take the form where the checker reads the join as
`sverify.asof_join`'s ranking, with the bound and the `on` column numbers of
one kind. Polars now refuses a tolerance whose bound is of another kind than
the `on` column, as Spark did, and a NULL tolerance, which matches nothing and
which the proof doesn't cover. DuckDB runs both as the plan's range join.
