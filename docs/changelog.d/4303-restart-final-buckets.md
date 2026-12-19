### A restart that can't resume keeps the final buckets

A job whose sink holds final time buckets (`arrives_within`) no longer
rebuilds over them when it can't resume from the sink. This covers a source
that no longer serves the recorded version, a source behind it, and a table
dropped and created again. The restart raises `ValueError`, says why it
could not resume and how to recover, and the sink keeps its rows. Before, it
computed the view from the current source and replaced the sink, which lost
buckets whose rows the source had expired. The sink's contract record has a
new optional field, `retention`, that names the bucket column, the last
final bucket, and how many rows of final buckets the source expired. Where
that count isn't 0, a restart that would compute the view again, after a
change of plan, of sverify or of the engine, is refused too; with no expiry
it computes the view again as before. A record without it, from an earlier release, can't show the
sink holds no final bucket, so such a restart is refused for a node that
drops buckets. A job that resumes takes its watermark at least as late as
the record's last final bucket needs, so deleting the source's latest rows
no longer reopens a final bucket
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).
