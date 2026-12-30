### An audit checks old rows that the table's metadata vouched for

`refresh(audit=True)` checked a precondition that a Delta `CHECK` or an Iceberg table's metadata had proved on the
first load and on the rows inserted since. A row that an earlier refresh without an audit took on the metadata's word
stayed unseen while the job ran ([#5916](https://github.com/AlexanderNenninger/sverify/issues/5916)). An audit now
checks every row of each source, unchanged tables too, and raises `AuditError` where the metadata is wrong.

An audit doesn't compare a column that neither the node nor its preconditions read, where sverify keeps the source's
rows itself. The docs now say so ([#5923](https://github.com/AlexanderNenninger/sverify/issues/5923)).
