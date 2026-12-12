### An engine recognises its own fired checks

`ProfilePlugin.fired_check` says whether an error is one of the engine's
run-time checks firing, and returns the check's message without the value it
fired on ([#3614](https://github.com/AlexanderNenninger/sverify/issues/3614)).
A refresh holds a node whose check fired. Before this change, sverify
recognised only DuckDB's, Polars's, Spark's and Snowflake's checks, so on an
engine from outside a fired check failed the refresh as a crash. DuckDB,
Polars, Spark and Snowflake classify their errors as before. `PLUGIN_API` is
10: engine packages need the same release.
