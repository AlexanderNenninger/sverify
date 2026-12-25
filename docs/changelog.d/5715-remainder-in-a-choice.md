### Known issue: on DuckDB and Spark, a product of decimals can be rounded in a choice or a union

A proved query can round a product of two decimals, or a remainder of one, to fewer decimal places than it has,
at a first run too ([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). There are two cases:

- A choice, on DuckDB and Spark: the query chooses between a value with fewer decimal places and a remainder of a
  product, in this order. Sums, averages, arithmetic, comparisons and filters over
  `ibis.ifelse(late, price, (price * rate) % 5)` are then wrong. A constant or a whole number in the place of `price`
  does the same.
- An Ibis union, seen on DuckDB: one input has a column with fewer decimal places, another a product or its
  remainder. A sum, a filter or a calculation after the union can then be wrong. The union's own rows are right, and
  so is the same query written in SQL.

Polars refuses the first kind. Cast before the choice or the union:

- In a choice, cast the remainder to as many decimal places as both factors have together:
  `((price * rate) % 5).cast("decimal(13, 4)")` for two columns with 2 places each. This was right on DuckDB and
  Polars; we haven't run it on Spark.
- In a union, cast the column in every input, also in the one without the product, to one type with enough decimal
  places for all of them. With `a` as `decimal(9, 2)` and `r` as `decimal(12, 3)`, a product has 5:

  ```python
  wide = "decimal(18, 5)"
  t.select(x=t.r.cast(wide)).union(t.select(x=(t.a * t.r).cast(wide)))
  ```

  A cast to the type that Ibis gives the product, here `decimal(12, 3)`, changes nothing
  ([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)).
