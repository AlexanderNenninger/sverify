### A job that a fault stopped says to restart it first

If a fault stopped a refresh part-way, over a sink of your own that keeps final time
buckets and can't be read back, the next refresh could raise `SinkKept` and advise a new
sink. A restart is often enough and keeps the sink, so the message now names it first,
and the new sink for the case that the restart stops too. Over a source that forgets
rows, such as `from_query`, the advice stays a new sink, since a restarted job would
replace the old rows
([#6429](https://github.com/AlexanderNenninger/sverify/issues/6429)).
