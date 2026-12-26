### An empty file listing is no empty state

On Polars and Spark, a view's state is Parquet files that the engine writes.
A refresh whose listing of the new files came back empty, for example because
the directory could not be read at that moment, took them for no rows and
lost the change, under a verdict that said the view was proved. Such files
are now measured through the engine, and the refresh stops with an error where
the engine finds none either. The files that Spark writes for a sink are
listed the same way before the sink commits them
([#5803](https://github.com/AlexanderNenninger/sverify/issues/5803)).
