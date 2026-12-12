### A table dropped and created again at the same version is read in full

A `DeltaSource` or `IcebergSource` dropped and created again with as many
commits as before is back at the version the pipeline holds. The refresh
called it unchanged and kept the old table's rows; it now reads the new table
in full and replaces them. A sink whose table was dropped and created empty
had no record, and the next refresh wrote only the latest change into it; it
now writes the whole table
([#3751](https://github.com/AlexanderNenninger/sverify/issues/3751)).
