### Sinks of queries with one constant at two integer widths are recomputed once

Where two parts of a query compute the same constant or `NULL` as integers of different widths, such as `1::INT` in one input of a join and `1::BIGINT` in the other, the plan changes, so the next refresh of its sink computes the table again once. New tables get each column's own width. A column that an older release stored too wide keeps its type, and its values are the same. To narrow it, write the table anew ([#7082](https://github.com/AlexanderNenninger/sverify/issues/7082)).
