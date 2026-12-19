### Each transform's result keeps its own proof

- Two transforms that return their input as it is, applied to one source,
  each keep their own proof: a node's report is no longer the later
  transform's ([#4498](https://github.com/AlexanderNenninger/sverify/issues/4498)).
- A transform stacked on another (`@sv.transform` over `@sv.transform`) keeps
  and proves its own `requires` and `ensures`, which the inner transform's
  used to replace ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
