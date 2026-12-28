### A job on DuckDB goes on writing its Iceberg sink after it refused a NULL

After a refresh refused rows with a NULL in a column that the node promises to be NOT NULL, each later refresh of the same job failed with pyiceberg's `ValueError: Mismatch in fields`, also once the source was repaired ([#6414](https://github.com/AlexanderNenninger/sverify/issues/6414)). A restarted job wrote the right rows, and no wrong rows were stored.

DuckDB marks a column in a Parquet file as required only where its statistics rule out a NULL, and a table that held one keeps those statistics. sverify now checks the file, and writes it again with the column required where it has no NULL.
