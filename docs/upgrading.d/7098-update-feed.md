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
vacuum removed old files that held changed rows, a refresh reads the whole table.

A refresh can need much more memory than before, if a table had its change feed on and an `update`,
`delete` or `merge` touches many of its files
([#7121](https://github.com/AlexanderNenninger/sverify/issues/7121)). In a table of 10 files, with a
commit that touches every file, the peak went from 230 MB to 1.6 GB at 4 million rows, and from
470 MB to over 4 GB at 10 million. Where it touches one file, it went from 180 to 290 MB and from
450 to 680 MB. Appends need as little as before. If a job runs out of memory, split the update into
commits that touch a part of the files each, such as one partition, and refresh after each. DuckDB's
`memory_limit` doesn't help. A table without a change feed needs less memory than before, or about
the same where every file is touched.

Two kinds of jobs can stop where they went on before:

- A node with `arrives_within`, over a table with its change feed on, if an update or a delete was
  followed by a vacuum that removed the old files before the node's next refresh. The error names
  the commit. To avoid it, refresh the node more often than the vacuum's retention. A table without a
  feed had this stop before.
- A restarted job whose sink has final time buckets, if another writer compacted the sink and the
  log doesn't give the number of rows of each file. It stops with `SinkKept`. A sink without final
  buckets is computed again in full. sverify's own compaction and deltalake's both record the
  numbers.
