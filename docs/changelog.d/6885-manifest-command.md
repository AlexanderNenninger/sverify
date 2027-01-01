### An engine's manifest without a Lean build

- `sverify manifest derive BASE NAME` writes the manifest of an engine that runs its plans on DuckDB, Polars or Spark. `sverify manifest seal FILE` checks a manifest that you wrote by hand and seals it ([#6885](https://github.com/AlexanderNenninger/sverify/issues/6885)).
- The error for a plugin whose profile names no manifest says which command writes one.
