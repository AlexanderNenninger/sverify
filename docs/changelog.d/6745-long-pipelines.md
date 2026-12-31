### A pipeline of hundreds of Ibis steps no longer stops with a `RecursionError`

A pipeline of 400 steps that hands on a double column stopped with a raw
`RecursionError`, where one with integers only worked. Both work now. A
pipeline with more steps than Python's stack has room for, from about 250 to
500 depending on the steps, raises `Unsupported` with a way out
([#6745](https://github.com/AlexanderNenninger/sverify/issues/6745)).
