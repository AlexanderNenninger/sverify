### Rows that a source deletes around a stopped refresh are counted right

Two faults with `on_violation="quarantine"` and a source of your own that sends its deletes. Each needs a refresh that
stopped in between its writes, and each could leave a wrong row in the sink without an error:

- The stopped refresh had read more copies of a row, and the source deleted some before the restart. The quarantine then
  listed one too many ([#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)).
- The stopped refresh had read a delete of a row in quarantine, and had written the sink. The restarted job set the row
  aside again, and if the source sent it once more, the sink kept another row with the same key
  ([#6688](https://github.com/AlexanderNenninger/sverify/issues/6688)).

The restarted job now counts such rows as the source has them. Delta tables, `from_frame`, `from_files` and `from_query`
gave the right rows before.

A sink that an earlier release left with such a row isn't repaired. Delete the row from the sink, or write the node to a
new sink if the source still has all its rows.
