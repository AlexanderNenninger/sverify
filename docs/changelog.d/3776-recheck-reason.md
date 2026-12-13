### The re-check route says why it is off

When `report.run` can't run a plan verified under an engine's semantics on
another engine, the reason for skipping the re-check route now says what is
true: a contract checked under an engine's semantics carries the
reference's verdict, which licenses no run on that engine. The route returns with native Polars runs
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). The
re-check no longer starts the checker to reach that answer.
