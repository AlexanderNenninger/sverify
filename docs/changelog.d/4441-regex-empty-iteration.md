### A regex repetition ends at an empty iteration, as in RE2

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `regexp_extract('ab', '(|a)?', 0)` is `''`, as DuckDB gives it. The
  checker's regex evaluator skipped the empty alternative and matched `a`.
