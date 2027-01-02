### Wrong rows after an `UPDATE` by deltalake before 1.8.0, over a Delta change feed

A node over a Delta table with its change feed on (`delta.enableChangeDataFeed`) could keep wrong rows, without an error, after an `UPDATE` in the source. deltalake before 1.8.0 writes a wrong feed in two cases ([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)):

- A row's new values equal another row's, such as a status set to `done` beside an equal row that has it already. The feed lacks rows, so a count was too low and a row was missing.
- The update sets a column to a random value, such as `uuid()`. The feed has other values than the table.

A refresh now trusts the feed of an `UPDATE` only where the table's log names deltalake 1.8.0 or later as its writer, and reads the table's snapshot otherwise.

You are affected if deltalake 1.7.0 or older ran `update` on such a table, and two of its rows can be equal in every column, or an update set a random value. The program that ran the `UPDATE` counts, and not the deltalake that sverify runs with. Its `merge`, `delete`, partial overwrites and appends are right, tested from 1.5.0 on. A node that is stored wrong stays so until it is computed again in full: write it to a new sink.

Some refreshes get slower, since they read the snapshot: after each `UPDATE` by an older deltalake, until you update it in the program that writes the source, and after an `UPDATE`, `MERGE`, `DELETE` or partial overwrite by Spark that writes a change file, until Spark's feed is tested ([#7103](https://github.com/AlexanderNenninger/sverify/issues/7103)).
