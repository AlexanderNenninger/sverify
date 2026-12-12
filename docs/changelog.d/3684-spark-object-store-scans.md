### Spark reads object-store tables itself

Spark reads a Delta table on S3 with its own Parquet reader, on a local
session, a cluster and Spark Connect, instead of through Arrow in the driver.
The driver no longer opens a file's Parquet footer: columns are found by field
id or physical name, and Spark no longer refuses a file whose column types
differ from the table's. Spark reads the files at the table's types, as the
format's protocol has them written. A scan with a `where` on a
Connect or cluster session is still refused
([#3684](https://github.com/AlexanderNenninger/sverify/issues/3684),
[Spark](engine-spark.md#reading-tables-in-object-stores)).
