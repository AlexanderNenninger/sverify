### The rows of a `VALUES` bound its columns

The checker knew nothing of the values a `VALUES` writes, so `SELECT r + 100 FROM range(100)` was
unproved for an overflow that can't happen. Each column is now described by its rows: the smallest
and the largest number, whether one is NULL, and the strings of a short list. Arithmetic over a
constant list, `range` or `ibis.memtable` is proved where its rows stay in range, and a list with a
row that overflows is still reported
([#5415](https://github.com/AlexanderNenninger/sverify/issues/5415)).
