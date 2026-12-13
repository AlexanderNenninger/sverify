### `Dialect.asof_join` can take the two sides' aliases

- `Dialect.asof_join` has two keyword parameters, `aliases` and `kinds`: the
  names of the two sides and the kinds their keys and `on` columns are
  compared at. A dialect gets them where it sets `Dialect.asof_sides`, as
  Spark's does to write the join as one relation over both sides
  ([#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). A
  dialect without the flag is called as before.
