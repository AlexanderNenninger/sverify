### DuckDB's refusals carry their hint in a field of its own

- Four refusals of DuckDB's SQL now set `UnsupportedError.hint`: a misplaced underscore in a number, `date_bin`, a unit that is not a string constant, and an interval with `ago`. Their messages are unchanged ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
