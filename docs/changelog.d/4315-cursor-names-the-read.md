### Two jobs over one `from_files` or `from_query` source no longer lose rows

Two overlapping jobs that read one source with a cursor (`from_files`, `from_query`, or a source
of your own with `restore`) and wrote one sink could lose rows without a message. Each numbered
its own reads. If one job read a file, and the other read that file and a newer one together,
both called it version 2: the second skipped its write, and the newer file's rows never reached
the sink. The recorded cursor now says what a job has read. A job that finds another job's read
in its sink starts over from the sink and reads on from there, and the refresh report says so
([#4315](https://github.com/AlexanderNenninger/sverify/issues/4315)).

- If the other job writes during a refresh, the refresh starts over and tries once more, where
  0.12.0 skipped its write without a message. If the other job writes in that time too, the
  refresh raises `ConcurrentWriteError` and writes nothing.
- A sink of your own with `keeps_retired = True` that can't be read back takes one job only. A
  second job's refresh raises `ConcurrentWriteError`.

You can be affected if two such jobs overlapped under 0.12.0 or earlier. A `DeltaSource` was
never affected. This release doesn't repair a sink that already lacks rows. To check one, write
the node to a new sink and compare the two tables. An audited refresh after a restart
(`refresh(audit=True)`) also finds missing rows, but not in final time buckets. It now names what
it left out: `audit: matches recomputation; final buckets through 2026-11-03T01:00:00 not
compared`.
