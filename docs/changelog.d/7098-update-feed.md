### A Delta source's changes are read from its files, and not from its change feed

A node over a Delta table with `delta.enableChangeDataFeed` could keep wrong rows, without an error, because the change files that deltalake writes can be wrong ([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)). Four faults are known:

- **`update` before deltalake 1.8.0, and `merge` before 0.25.0:** the feed lacks rows where a row's new values equal another row's in every column, such as a status set to `done` beside an equal row that has it already. It has other values than the table where a column is set to a random value, such as `uuid()` ([DL-9](upstream/bugs/DL-9.json)).
- **`update`, `delete`, `merge` and an overwrite with a predicate, over files that deltalake 1.7.0 or older wrote:** where the predicate reads a column that holds a single value and NaN in a file, deltalake writes that value in place of NaN, into the table too. In files that 1.6.6 or older wrote, the last digits of a large decimal are lost the same way ([DL-10](upstream/bugs/DL-10.json)).
- **`delete` and an overwrite with a predicate, with deltalake 1.8.0 too:** rows with NaN that the table keeps are in the feed as deleted ([DL-11](upstream/bugs/DL-11.json)).
- **Any commit, an append too, with any deltalake:** an empty text as a partition value is NULL in the table and `''` in the feed ([DL-12](upstream/bugs/DL-12.json), [#7111](https://github.com/AlexanderNenninger/sverify/issues/7111)).

A refresh now reads the files that the commits removed and added, and never the feed. So the feed can be off, and a table without one is no longer read as a whole on each refresh. The report says, for example, `Δ = snapshot v3 − snapshot v1, by the 1 file(s) removed and the 2 added`, and the source's `mode` is `snapshot_diff`, where it was `change_feed`.

The whole table is still read if it has deletion vectors or a column mapping, if its columns changed, or if a vacuum removed the old files. After a vacuum, sverify can skip commits that only rearranged rows, such as a compaction, if the log shows as many rows in each partition as before. deltalake's compaction can break that for one text, `__HIVE_DEFAULT_PARTITION__` ([DL-13](upstream/bugs/DL-13.json)). Sinks check this too before they resume past another writer's compaction.

On Polars, a delete in the source no longer stops a node that groups by a struct or a list and takes a minimum or maximum.
