### A query with many left joins is checked as fast as one with inner joins

`verify` took about three times as long with every further `LEFT JOIN` below an
expression that can raise, such as a sum of two columns: 70 s for 14 joins, since 0.12.0.
The check of `SELECT t.v + r0.x` above 14 joins takes well under a second again
([#6378](https://github.com/AlexanderNenninger/sverify/issues/6378)).
