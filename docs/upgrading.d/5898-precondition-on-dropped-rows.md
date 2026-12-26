A job whose Delta or Iceberg source holds a row that breaks a precondition, and
that an earlier release didn't see because the query drops the row, raises
`PreconditionError` at its next batch, as it does at a restart. Correct the row in
the source, or state a looser precondition.

A node that joins two such sources, each with a precondition, may lack the rows
that two bad rows join to. If you loosen the preconditions, run one refresh with
`audit=True`: it raises `AuditError` where the stored table lacks a row. Then
write the node to a new sink, and keep the old table until you have compared
them.
