### A relative tolerance no longer accepts values that overflow

`within(rel=...)` called two doubles of opposite sign near the largest double equal when
`rel` was above about 1.8, such as `1e308` and `-1e308` with `rel=1.9`: the gap and the
bound both overflowed to infinity. Sverify now compares them exactly where either
overflows ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
