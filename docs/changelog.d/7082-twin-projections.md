### The same constant at two integer widths keeps both

Fixes a wrong column type under a `proved` report, in 0.13.3 and before. Where two parts of a query computed the same constant or `NULL` as integers of different widths, such as `1::INT` in one input of a join and `1::BIGINT` in the other, both columns came back with the wider type, and a sink stored it so. The values were right. [Upgrading](upgrading.md) says what happens to a table stored from such a query ([#7082](https://github.com/AlexanderNenninger/sverify/issues/7082)).
