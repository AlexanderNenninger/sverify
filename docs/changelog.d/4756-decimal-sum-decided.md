### A decimal SUM below 38 digits no longer reads the whole input

- A view kept per group whose decimal `SUM` or `AVG` has a state below 38
  digits (a column of 27 digits or fewer) takes no whole-input check on a
  refresh: the store adds each group's sum at 38 digits and holds the
  refresh where it leaves the state's type, naming the assumption as the
  report does. A first build and a recompute still check the whole input
  first ([#4756](https://github.com/AlexanderNenninger/sverify/issues/4756)).
- A refresh that recomputes such a view names that check in its summary.
