### An empty file listing is no empty state

On Polars and Spark, a view's state is Parquet files that the engine writes. A refresh
whose listing of the new files came back empty took them for no rows, so the sink was
created empty or lost the change, under a verdict that said the view was proved
([#5803](https://github.com/AlexanderNenninger/sverify/issues/5803)). It happened on Spark
when `SVERIFY_STATE_LOCATION` was a relative path and the job changed its working directory
after Spark had started ([#5832](https://github.com/AlexanderNenninger/sverify/issues/5832)),
and it could happen where the driver doesn't see the files or can't read the directory.

- Where the driver finds no files, the engine now counts the rows, and the refresh stops with
  an error if the engine finds none either. On a cluster or a Spark Connect session the
  engine always counts them, which costs a small Spark job for each new part.
- A relative `SVERIFY_STATE_LOCATION` is made absolute once, at the first write.
- The files that Spark writes for a sink are listed the same way before the sink commits them.
