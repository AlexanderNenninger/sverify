### `unproved` follows the verdict

`report.unproved` now lists a postcondition the checker proves that rests on what the
lenses ignore, as the verdict counts it, where it listed only the ones not proved. A
composition that fails for that reason names the condition, OpenLineage and ODCS no
longer call it proved, and the report's JSON, now format 7, writes it `fail` with rule
`lenses` where format 6 wrote it `pass`. `Report.from_json` reads both formats
([#4936](https://github.com/AlexanderNenninger/sverify/issues/4936),
[upgrading](upgrading.md#from-011-to-012)).
