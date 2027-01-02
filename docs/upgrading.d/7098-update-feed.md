A node over a Delta table with its change feed on can hold wrong rows
([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098),
[#7111](https://github.com/AlexanderNenninger/sverify/issues/7111)) if one of these happened. The
program that changed the table counts, and not the deltalake that sverify runs with.

- deltalake 1.7.0 or older ran `update`, or deltalake before 0.25.0 ran `merge`, and an updated row
  became equal, in every column, to another row of the same data file, or a column was set to a
  random value such as `uuid()`. Only the second can happen in a table with a unique key.
- Any version ran `update`, `delete`, `merge` or an overwrite with a predicate on a `double` column
  with NaN, or on a large `decimal` in files that deltalake 1.6.6 or older wrote.
- The table is partitioned by a text column that has the empty string as a value. The node then has
  `''` where the table has NULL.

After the upgrade new changes are read correctly, but sverify doesn't look for rows that are wrong
already: write such a node to a new sink, which computes it in full.

In the second case deltalake may have written a wrong value into the source table itself: a column's
only other value in place of NaN, or a decimal without its last digits. sverify reads what the table
holds and can't repair it. Updating deltalake to 1.8.0 doesn't protect files that an older version
wrote.

A source's `mode` in a refresh report is now `snapshot_diff` instead of `change_feed` for a Delta
table. Code that reads the mode may need the new name. After a commit that adds a column, and where a
vacuum removed old files that held changed rows, a refresh reads the whole table. A node with
`arrives_within` stops in the second case if the log can't show that its rows are new: refresh it
more often than the vacuum's retention.
