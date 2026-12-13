## errors.AuditError


In audit mode, the change feed or a view disagrees with recomputation.


Usage

``` python
errors.AuditError()
```


Raised by `refresh(audit=True)`, which compares each batch with the new snapshots and every node with its recomputation before committing anything: when this is raised, nothing was applied.
