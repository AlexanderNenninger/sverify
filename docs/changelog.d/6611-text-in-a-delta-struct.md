### Text in a Delta table's struct, on Polars

delta-rs stores text and binary values under other Arrow types when it writes a file again, for a delete,
an update or, from deltalake 1.7.0, a compaction. On Polars, a node over a table with such a value inside a struct then stopped with
an `UnsupportedError` ([#6611](https://github.com/AlexanderNenninger/sverify/issues/6611)). sverify now reads
these files, as it did for text outside a struct. An integer, float or decimal inside a struct or map must still
have the table's type.
