### A struct that only the query has is refused on Polars

`run` and `refresh` on Polars refuse a query where the result has a struct that the query builds from constants and no table has ([#6896](https://github.com/AlexanderNenninger/sverify/issues/6896)). Before, its fields were called `f0`, `f1`, and a pipeline could store them as NULL. The error is a `RouteError`, or an `UnsupportedError` where a table that the query reads has a struct column. Select the values as columns of their own:

```python
t.select("id", a=ibis.literal(1))  # instead of s=ibis.literal({"a": 1}, type="struct<a: int64>")
```

A table that a pipeline already stored with such a struct may hold NULLs in place of its values, or the field names `f0`, `f1`. sverify leaves it as it is, and the old query no longer writes to it. Build a new table with the new query.
