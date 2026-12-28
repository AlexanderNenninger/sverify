### A job that a fault stopped says when a restart is enough

If a fault stopped a refresh right after its write, over a sink of your own that keeps
final time buckets and can't be read back, the next refresh could raise `SinkKept` and
advise a new sink. A restart is enough there while the sources haven't changed since the
sink's last commit, and it keeps the sink. The message now says so before it names the
new sink ([#6429](https://github.com/AlexanderNenninger/sverify/issues/6429)).
