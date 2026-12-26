A job whose Delta or Iceberg source holds a row that breaks a precondition, and
that an earlier release didn't see because the query drops the row, raises
`PreconditionError` at its next batch, as it does at a restart. Correct the row in
the source, or state a looser precondition.
