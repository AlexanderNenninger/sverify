### Nested conditions over doubles verify faster

`COALESCE(CAST(sign(x) AS INTEGER), i)` took the checker 9 s, and over a minute with three preconditions. It now takes 0.3 s without one ([#6558](https://github.com/AlexanderNenninger/sverify/issues/6558)). For each check that a plan leaves out, the checker asked whether an engine must keep it against an overflow to infinity, and described the rows for that also where no operation can overflow.
