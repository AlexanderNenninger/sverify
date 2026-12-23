### DuckDB refuses a plan in its input's row order while `preserve_insertion_order` is off

A plan that follows its input's row order numbers the copied rows with `rowid`. With `preserve_insertion_order` off, DuckDB's parallel insert numbers them in any order, so such a plan could follow another order than its input's. The run now raises `UnsupportedError`, which names the setting. Unordered plans still run, with the warning as before. ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))
