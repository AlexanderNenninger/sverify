## errors.AuditError


In audit mode, the change feed, a view or the table metadata disagrees


Usage

``` python
errors.AuditError()
```


with the data.

Raised by `refresh(audit=True)`, which compares each batch with the new snapshots, every node with its recomputation, and every precondition proved from metadata with the rows, before committing anything: when this is raised, nothing was applied.
