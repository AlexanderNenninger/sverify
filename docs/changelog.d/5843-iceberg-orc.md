### An Iceberg table with ORC data files is read again

Over an Iceberg table with an ORC data file, DuckDB and Polars stopped with an error such as `No magic bytes found at end
of file`, as sverify gave them the file as Parquet. sverify now reads such a table through pyiceberg
([#5843](https://github.com/AlexanderNenninger/sverify/issues/5843)). pyiceberg reads no Avro data files.
