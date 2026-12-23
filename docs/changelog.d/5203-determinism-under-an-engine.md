### What is determined under an engine's semantics

- A view over several transformations verified under `semantics="duckdb"` is no longer taken as determined where one of them picks rows by a value DuckDB leaves open, such as the group with the smallest sum of doubles. Before, only the last transformation counted ([#5203](https://github.com/AlexanderNenninger/sverify/issues/5203)).
- sverify-dbt: a model's `deterministic` is false where the engine's own profile leaves a value open, a sum of doubles for instance. It repeated the flag of the portable semantics before ([#5203](https://github.com/AlexanderNenninger/sverify/issues/5203)).
- After a `HAVING` that the check on the data does not cover, such as one on a mean of double sums, no column's bound counts as proved, since the engine may keep other groups ([#5219](https://github.com/AlexanderNenninger/sverify/issues/5219)).
