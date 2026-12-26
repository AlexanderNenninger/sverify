### A batch raises on a bad row that the query drops

A node reads only the rows of a Delta or Iceberg source that its query can use.
A row that broke a precondition and that the query drops was then never checked:
the running job took it, and the next restart raised `PreconditionError`. The
batch now raises
([#5898](https://github.com/AlexanderNenninger/sverify/issues/5898)).

- Two joined tables could each hide the other's bad row. The row that the two
  join to was then missing from the result, without an error.
- A source with preconditions of its own is now read whole, which takes longer
  where a refresh skipped files before. That includes a source whose only
  precondition is that a `NOT NULL` column has no NULLs, since a table can drop
  its `NOT NULL` later.
- A table that an earlier release stored may lack such a row, and a restart
  under looser preconditions resumes from it. `refresh(audit=True)` finds it.
