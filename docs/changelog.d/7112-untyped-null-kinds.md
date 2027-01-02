### A cast of a value beside an untyped NULL column is kept

Fixes wrong values under a `proved` report, in 0.13.3 and before. An Ibis column made with `ibis.null()` has no type, and the checker took it for an integer. In the steps after a `coalesce`, an `ifelse` or a `fill_null` of it with a double or a boolean, a cast to an integer was dropped: 1.5 stayed 1.5, where the cast gives 1. The value now has its own type in every step. [Upgrading](upgrading.md) says what happens to a table stored from such a query ([#7112](https://github.com/AlexanderNenninger/sverify/issues/7112)).

More such queries are proved: comparisons, unions, text and date functions over the value, which were refused. Some that were `proved` are refused, such as `max` of a list, which no engine ran.
