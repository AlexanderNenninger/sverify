A node over a Delta table with its change feed on can hold wrong rows if deltalake 1.7.0 or older
ran `update` on that table, and a row it updated became equal, in every column, to another row of
the same data file ([#7098](https://github.com/AlexanderNenninger/sverify/issues/7098)). Tables with
a unique key aren't affected. After the upgrade new updates are read correctly, but sverify doesn't
look for rows that are wrong already: write such a node to a new sink, which computes it in full.
