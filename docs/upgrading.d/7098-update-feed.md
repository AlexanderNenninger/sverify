A node over a Delta table with its change feed on can hold wrong rows
([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)) if one of these changed the
table. The program that changed it counts, and not the deltalake that sverify runs with.

- deltalake 1.7.0 or older ran `update`, or deltalake before 0.25.0 ran `merge`, and an updated row
  became equal, in every column, to another row of the same data file, or a column was set to a
  random value such as `uuid()`. Only the second can happen in a table with a unique key.
- Any version ran `update`, `delete`, `merge` or an overwrite with a predicate on a `double` column
  with NaN, or on a large `decimal` in files that deltalake 1.6.6 or older wrote.

After the upgrade new changes are read correctly, but sverify doesn't look for rows that are wrong
already: write such a node to a new sink, which computes it in full.

In the second case deltalake may have written a wrong value into the source table itself: a column's
only other value in place of NaN, or a decimal without its last digits. sverify reads what the table
holds and can't repair it. Updating deltalake to 1.8.0 doesn't protect files that an older version
wrote.

A refresh now reads the whole table after an `UPDATE`, a `MERGE`, a `DELETE` of some rows or an
overwrite with a predicate, so plan for its run time. Appends are still read from the feed. A node
with `arrives_within` stops after such a commit if a vacuum has removed the files that the node last
read, as it does over a table without a feed: refresh it more often than the vacuum's retention.
