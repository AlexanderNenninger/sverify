### An Iceberg snapshot carries only the contract of the write it holds

`IcebergSource` read the facts of every snapshot from the table's current
contract, when every snapshot shared its plan. A snapshot written before a
restart that added a requirement, or a rollback to one, then claimed a
guarantee its rows broke. Each write now records its contract's digest in its
snapshot's summary, and a snapshot takes the contract with that digest from
the table's metadata, now or earlier. A rollback keeps the guarantees of the
write it returns to, and a snapshot whose contract's metadata is gone claims
none ([#4308](https://github.com/AlexanderNenninger/sverify/issues/4308)).
A snapshot written by sverify 0.11 or earlier names no digest, and its plan
and epoch decide, as before.
