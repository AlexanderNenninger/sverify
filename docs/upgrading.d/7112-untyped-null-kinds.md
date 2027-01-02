### Tables with a cast beside an untyped NULL column held wrong values and are recomputed once

Two kinds of tables are computed again in full, once, at the first refresh after this upgrade ([#7112](https://github.com/AlexanderNenninger/sverify/issues/7112)):

- Tables that held wrong values. Their query casts a `coalesce`, an `ifelse` or a `fill_null` of an `ibis.null()` column and a double or a boolean to an integer. Older releases left the cast out and stored 1.5 where the cast gives 1. The refresh corrects the values and the column's type. Check what read these tables in the meantime.
- Tables whose values were right. Their query uses such a value in a later step in another way, for example in a sum or a comparison, and its plan changes.

To find the queries, search for `ibis.null()` without a type.
