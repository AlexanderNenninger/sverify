### A window function over distinct values is refused

([#4438](https://github.com/AlexanderNenninger/sverify/issues/4438))

- The checker read `SUM(DISTINCT x) OVER (...)` as `SUM(x) OVER (...)`: the
  reader rebuilt the window's measure without its invocation. It now refuses
  a window function with `AGGREGATION_INVOCATION_DISTINCT`, and an unknown
  invocation, as it refuses them in an aggregate.
