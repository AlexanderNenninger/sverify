### A filter on a struct field no longer skips files by a column's bounds

A source filter on a nested field, such as `where="s.x = 'a'"`, no longer
uses the file statistics of a top-level column with the same last name
(`x`). Before, a file whose top-level `x` was `'z'` was skipped although its
struct field `s.x` matched
([#4311](https://github.com/AlexanderNenninger/sverify/issues/4311)).
