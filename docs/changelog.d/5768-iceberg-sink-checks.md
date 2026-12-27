### An Iceberg sink checks its rows against what it promises

`IcebergSink` recorded a node's guarantees as facts about every row, and committed rows without checking them. Where a source's files break a CHECK constraint the source declares, the sink stored such rows and a node reading it trusted the promise. It now raises `PostconditionError` and commits nothing, as `DeltaSink` does. `DeltaSink` also checks the guarantees by their plans where no engine reads one of them as SQL ([#5768](https://github.com/AlexanderNenninger/sverify/issues/5768)).
