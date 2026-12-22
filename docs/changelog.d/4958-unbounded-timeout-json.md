### The JSON of `sverify check` writes an unbounded time budget as 0

`--timeout inf` (and `SVERIFY_TIMEOUT=inf`) put `Infinity` into the `budget.timeout` of `--format json`, which a strict JSON parser rejects. It now writes `0`, the value that turns the limit off ([#4958](https://github.com/AlexanderNenninger/sverify/issues/4958)).
