### Wrong rows after an `UPDATE`, `DELETE` or `MERGE` on a Delta source with its change feed on

A node over a Delta table with `delta.enableChangeDataFeed` could keep wrong rows, without an error, because the change files that deltalake writes can be wrong ([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)). Three faults are known:

- **`update` before deltalake 1.8.0, and `merge` before 0.25.0:** the feed lacks rows where a row's new values equal another row's in every column, such as a status set to `done` beside an equal row that has it already. It has other values than the table where a column is set to a random value, such as `uuid()` ([DL-9](upstream/bugs/DL-9.json)).
- **`update`, `delete`, `merge` and an overwrite with a predicate, over files that deltalake 1.7.0 or older wrote:** where the predicate reads a column that holds a single value and NaN in a file, deltalake writes that value in place of NaN, into the table too. In files that 1.6.6 or older wrote, the last digits of a large decimal are lost the same way ([DL-10](upstream/bugs/DL-10.json)).
- **`delete` and an overwrite with a predicate, with deltalake 1.8.0 too:** rows with NaN that the table keeps are in the feed as deleted ([DL-11](upstream/bugs/DL-11.json)).

A refresh no longer reads the change file of any commit. After a commit that has one, it reads the table's snapshot and compares it with what it has. The report names the commit. Appends and overwrites of the whole table are still read from the feed.

**Refreshes after such a commit get slower,** since they read the whole table: after an `UPDATE`, a `MERGE`, a `DELETE` of some rows or an overwrite with a predicate, by any program.
