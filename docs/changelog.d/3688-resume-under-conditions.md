### A restart under other conditions no longer resumes rows it never checked

A restarted job resumed a node from its sink when the conditions that set rows
aside (`on_violation="quarantine"`) had changed, and recorded the new contract
over the stored rows, which broke it; an Iceberg downstream node proved its
`requires` from that contract. A sink's record now names those conditions,
with their policy, in a new optional field `conditions`, and a restart under
other ones computes the node again and replaces the table. Conditions under
the error and hold policies change no row and are established again at
restart, so adding a passing one still resumes. A condition without a stable
text (a callable) that sets rows aside makes the node compute at every
restart, and `started` says how to state it instead.

A record written before the field names no conditions: the first refresh
after the upgrade computes each stored node once, and `IcebergSource` proves
nothing from such a record, checking the node's `requires` on the data. A
resumed node also checks its `on_unproved="check"` postconditions on the
stored rows, as a fresh one does
([#3688](https://github.com/AlexanderNenninger/sverify/issues/3688)).
