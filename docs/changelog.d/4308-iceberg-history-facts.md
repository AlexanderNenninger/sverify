### An Iceberg snapshot carries only the contract of the write it holds

`IcebergSource` read the facts of every snapshot from the table's current
contract, when every snapshot shared its plan. A snapshot written before a
restart that added a requirement, or a rollback to one, then claimed a
guarantee its rows broke. Each snapshot now takes the contract recorded while
it was current, and only where its own write is that contract's, by plan and
epoch ([#4308](https://github.com/AlexanderNenninger/sverify/issues/4308)).
