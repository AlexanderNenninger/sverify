A node over a Delta table with its change feed on can hold wrong rows if deltalake 1.7.0 or older
ran `update` on that table, or deltalake before 0.25.0 ran `merge` on it
([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)), and one of these holds:

- An updated row became equal, in every column, to another row of the same data file. This can't
  happen in a table with a unique key.
- The update or merge set a column to a random value, such as `uuid()` or `random()`. This can
  happen in any table.

After the upgrade new updates are read correctly, but sverify doesn't look for rows that are wrong
already: write such a node to a new sink, which computes it in full.
