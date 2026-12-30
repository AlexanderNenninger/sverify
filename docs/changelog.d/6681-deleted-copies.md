### Rows that a source deletes around a stopped refresh are counted right

Three faults with `on_violation="quarantine"` and a source of your own that sends its deletes. Each needs a refresh
that stopped around the sink's write, and each could leave a wrong row in the sink without an error:

- The stopped refresh had read more copies of a row, and the source deleted some before the restart. The quarantine then
  listed one too many ([#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)).
- The stopped refresh had read a delete of a row in quarantine, and had written the sink. The restarted job set the row
  aside again, and if the source sent it once more, the sink kept another row with the same key
  ([#6688](https://github.com/AlexanderNenninger/sverify/issues/6688)).
- The job stopped twice in a row, and the source deleted a row before the second stop
  ([#6699](https://github.com/AlexanderNenninger/sverify/issues/6699)).

In one case the job now keeps a row that 0.13.0 dropped. A refresh stops between its writes after it read another copy of
a row that the sink has, and the source's next batch names one delete. If the source deleted both copies, no row should
be left, and 0.13.0 got that right. If it had purged the other copy, one should be left, and 0.13.0 lost it. The job can't
tell the two apart, so it keeps the row, and the refresh says how many it kept.

Until the sink is written, the quarantine table now lists what a refresh changed in rows of their own, and a restarted
job counts from them ([how to](how-to-quarantine.md#storing-set-aside-rows)). The table has the same columns, and 0.13
reads it as before. Delta tables, `from_frame`, `from_files` and `from_query` gave the right rows before.

Let the last refresh on an earlier release finish before you upgrade. If it stopped between its writes, over a source
of your own that sends deletes, compare the copies in quarantine with the source afterwards. A sink that an earlier
release left with a wrong row isn't repaired: delete the row from it while the job isn't running, or write the node to a
new sink if the source still has all its rows.
