### The checker's `--raises` and `--assumed` see more of the plan

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `--raises` reports the domain error of a double `SUM`, `AVG` or variance
  that IEEE makes NaN from numbers, such as `+∞` and `-∞` in one group (D37).
  It returned the NaN.
- `--assumed` and `--may-raise` check the plan below a window. They stopped
  at the window.
