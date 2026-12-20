### Polars repeats the empty string without building copies

`REPEAT('', 3000000000)` built a list of three billion empty strings on
Polars and ran out of memory. The empty string now repeats zero times, which
gives the same `''`
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U24).
