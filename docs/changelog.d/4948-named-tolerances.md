### Tolerances are named

`sv.approx` and `sv.within` take `abs`, `rel` and `ulps` by name only: a bare number
meant relative in `approx` and absolute in `within`
([#4948](https://github.com/AlexanderNenninger/sverify/issues/4948)).
`Lenses.checker_json`, the checker's own encoding, is private; the report's JSON is the
form to store ([#4955](https://github.com/AlexanderNenninger/sverify/issues/4955),
[upgrading](upgrading.md#from-011-to-012)).
