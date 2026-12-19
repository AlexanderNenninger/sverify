### A foreign commit to the sink no longer skips the restart guard

When another writer changes rows of a Delta or Iceberg sink after the job's
last commit, the job can't resume from the sink. A restart then reads the
sink's last record. Where that record names final time buckets, or comes
from an earlier release, the restart raises `ValueError` as it does for
other restarts that can't resume, and the sink keeps its rows. Before, the
restart didn't see the record, computed the view from the current source
and replaced the sink, which lost buckets whose rows the source had expired
([#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)).
