### The check of a `SUM`'s overflow is proved

Where sverify can't bound a `SUM`, the job checks on the data that it fits its
type. A theorem now covers that check under the reference, for integer and
decimal `SUM`s of an aggregate
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)): if the
check passes, no such `SUM` leaves its type. Window `SUM`s and a
`SUM(DISTINCT x)` of anything but a decimal have no theorem yet. The checker's
report says in `assumed_check.covered` whether the theorem covers its checks.
