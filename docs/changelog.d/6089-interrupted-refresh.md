### A refresh that stops part-way no longer leaves wrong rows for the next one

A refresh that was interrupted, such as by Ctrl-C, could leave the job's memory half changed. The
next refresh in the same process then reported success over it. These cases are fixed:

- A source table was dropped and created again. The next refresh could store the old table's rows
  as the new ones ([#6089](https://github.com/AlexanderNenninger/sverify/issues/6089)). In 0.12.0
  and 0.12.1 an error while the node was computed was enough.
- The interruption came as a failed refresh was being undone, or as a source with a cursor
  (`from_files`, `from_query`, a `Source` of your own) took in new rows. The batch was never
  applied, or was applied twice.
- The interruption came right after a sink that can't be read back had taken its rows. The nodes
  after it read those rows from memory, and kept the ones of the refresh before.
- An interrupted refresh left rows set aside by `on_violation="quarantine"` out of step with the
  node ([#5696](https://github.com/AlexanderNenninger/sverify/issues/5696)).

A node now goes on from its state in memory only where every step before was finished or undone.
Otherwise it starts over from its sink, as a restarted job does, and the report says so. A node
without a sink is computed again from its sources, and rows that they have dropped are gone from
it. The refresh stops with `SinkKept` where a sink of your own keeps retired rows and can't be read
back, as those rows may exist nowhere else. After a run-time check fires, such a node goes on from
the state it had, where it used to replace those rows. A process that was restarted after the
interruption, before another refresh, wasn't affected.

Three cases that need no interruption are fixed as well (#5696): a refused batch no longer counts
expired rows, rows of another job that a check refuses no longer move this job's watermark, and
rows retired from memory no longer stay in `node.to_arrow()` after an error.
