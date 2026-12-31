### A node over a table with only struct, map or binary columns is computed again on Polars

0.13.2 corrected the counts of such a table on Polars, in SQL and in Ibis, but left a wrong count that was
already stored until a source of the node next changed
([#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)). Now such a node is computed again once, at its first refresh on Polars.
