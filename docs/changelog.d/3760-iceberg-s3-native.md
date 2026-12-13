### Iceberg tables on S3 read natively by every engine

An Iceberg table on S3 now reaches DuckDB, Polars and Spark as the Parquet files of its version, with its position and equality deletes, instead of being read into Python first. DuckDB and Polars read the files with the S3 options of the table's FileIO, credentials a REST catalog vends included; sverify writes them nowhere. Spark reads with its own credentials. On a cluster or Spark Connect, it refuses a table with more deleted positions than its query plan holds (10,000 in a file, 100,000 in all), since sverify reads them in the driver. A table in another store, or one whose catalog signs each S3 request, still reads through Arrow ([#3760](https://github.com/AlexanderNenninger/sverify/issues/3760)).

Polars now reads a Delta table on S3 with the source's `Storage` options. Before, it used the default credential chain alone, so a table behind explicit keys or a custom endpoint failed to read.
