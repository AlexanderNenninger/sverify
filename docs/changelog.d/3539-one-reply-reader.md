### A missing or malformed answer never proves anything

sverify now reads the checker's answers in one place, which stops with `CheckerVersionError` where an answer is missing, of another type, or contradicts itself. Before, some such answers counted as a yes. The checker sverify ships never gave one; a checker of another build could.

- A result that says `"false"` or `1` where `false` or `true` belongs, or an answer with too few or too many results, is refused ([#3539](https://github.com/AlexanderNenninger/sverify/issues/3539)).
- `to_substrait()` refuses a negative transfer answer that gives no reason ([#3542](https://github.com/AlexanderNenninger/sverify/issues/3542)).
- `Report.from_json` raises `ValueError` for a file whose findings don't add up to the `proved` it states, or that has none ([#3541](https://github.com/AlexanderNenninger/sverify/issues/3541)).
- The checker refuses a request whose `ensures`, `requires` or `depends` is not an array ([#3533](https://github.com/AlexanderNenninger/sverify/issues/3533)).
- Lean's tables come from the files sverify ships, so a checker call that fails can no longer make the SQL writers assume that an engine's `first`, `last` and `collect` skip a `NULL` ([#3594](https://github.com/AlexanderNenninger/sverify/issues/3594)). A process starts up to four checkers fewer ([#3595](https://github.com/AlexanderNenninger/sverify/issues/3595)). Another checker, set by `SVERIFY_CHECKER` or brought by an engine package, is still asked for its own.
- A run on Polars drops its per-row checks only where the checker says `true` for Polars ([#3536](https://github.com/AlexanderNenninger/sverify/issues/3536)), and every kept answer is asked again of a checker rebuilt in place ([#3640](https://github.com/AlexanderNenninger/sverify/issues/3640)).
