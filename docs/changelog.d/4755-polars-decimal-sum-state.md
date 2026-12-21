### A decimal SUM or AVG keeps its state on Polars

- A view that keeps a state per group for a decimal `SUM` or `AVG` now
  refreshes on Polars after its first build. The state is held at its own
  type in every plan, where the second refresh stopped on a column type
  mismatch
  ([#4755](https://github.com/AlexanderNenninger/sverify/issues/4755)).
