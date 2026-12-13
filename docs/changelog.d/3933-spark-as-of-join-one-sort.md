### `Dialect.asof_join` takes the two sides' aliases and kinds

- Breaking for a dialect plugin: `Dialect.asof_join` has two more
  parameters, keyword-only and required: `aliases`, the names of the two
  sides, and `kinds`, the kinds their keys and `on` columns are compared at.
  Spark's dialect needs them to write the join as one relation over both
  sides ([#3933](https://github.com/AlexanderNenninger/sverify/issues/3933));
  a dialect that writes its engine's own as-of join takes them and reads
  neither.
- `PLUGIN_API` is now 16: a dialect that overrides `asof_join` with the
  earlier signature fails when the writer calls it, so engine packages need
  the same release.
