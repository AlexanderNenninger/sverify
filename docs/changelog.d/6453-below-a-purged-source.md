### A node over another node's sink checks a row limit after a restart

A node that reads another node's sink could store more rows than its `requires` or
`ensures`, such as `sv.max_rows(3)`, allows, or two rows with one `sv.unique` key.
That happened after a restart, where the first node's source no longer returned an old
row (`from_query` or `from_files`). The condition was still taken as proved from the
source, though the first node's sink kept the old row. It is now checked on the stored
table, at the restart and with each batch: a batch that breaks it raises before the
second node is written, and the refresh report says what is checked and why
([#6453](https://github.com/AlexanderNenninger/sverify/issues/6453)). A key that the
first node passes on stays proved.

If an earlier release already stored too many rows, the first restart after the upgrade
stops. Raise the limit, or write both nodes to new sinks.
