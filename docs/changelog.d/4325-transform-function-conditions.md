### A transform's proof and guarantees state what was verified

These fixes make a transform's cached proof, the guarantees it passes on, and
its checks on data state exactly what was verified:

- A condition given as a function was cached by the function alone. After the
  state it captured changed, a call reused the proof made under the old state
  and checked the data under the new one. The cache now holds the condition
  the function states over the input's schema, so a changed condition is
  proved again
  ([#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).
- A transform's guarantees, and the preconditions it assumes of its inputs,
  are now the conditions as proved. Before, a downstream transform evaluated
  a function condition again under whatever state it captured by then
  ([#4470](https://github.com/AlexanderNenninger/sverify/issues/4470)).
- A postcondition proved only up to what the observation ignores (floats
  within a tolerance) is no longer a guarantee. `on_unproved="check"` now
  checks it on the data, as the verdict already counted it unproved
  ([#4471](https://github.com/AlexanderNenninger/sverify/issues/4471)).
- The cache now keys a transform's proof by the semantics it is proved under,
  including each `sv.sql` step's. A portable proof is no longer reused for
  the same SQL read under DuckDB's semantics
  ([#4472](https://github.com/AlexanderNenninger/sverify/issues/4472)).
