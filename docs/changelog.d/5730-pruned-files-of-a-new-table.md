### A Delta table created again no longer loses the rows of a file that has an old file's name

A `DeltaSource` with a `where`, or behind a node with a filter, skips the files whose statistics rule the condition out. It remembered that decision by the file's path. Where a job writes a folder with fixed file names and calls `convert_to_deltalake` again, a running process skipped a new file because of the old file's statistics. The rows were missing from the node and from its sink, also after a restart. sverify now decides again when a file's statistics differ.

Neither the plan nor the sink's record shows whether this happened. To check a sink whose source table was created again while a job ran, restart the job and call `refresh(audit=True)`: it raises `AuditError` and writes nothing if rows are missing. To compute the table again, write the node to a new sink, and keep the old table until you've compared them ([#5730](https://github.com/AlexanderNenninger/sverify/issues/5730)).
