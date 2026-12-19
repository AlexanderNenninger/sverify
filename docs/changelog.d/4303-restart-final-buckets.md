### A restart that can't resume keeps the final buckets

A job whose sink holds final time buckets (`arrives_within`) no longer
rebuilds over them when it can't resume from the sink. This covers a source
that no longer serves the recorded version, a source behind it, and a table
dropped and created again. The restart raises `ValueError`, says why it
could not resume and how to recover, and the sink keeps its rows. Before, it
computed the view from the current source and replaced the sink, which lost
buckets whose rows the source had expired
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).
