### A rewrite that changes a list's integer width isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
that declares a `VALUES` column of `list<i64>` as `list<i32>`, or a `CASE` whose branches are all
`NULL` at another integer width than the report's query. The checker now refuses both
([#6128](https://github.com/AlexanderNenninger/sverify/issues/6128)). `Report.output` gives such a
`CASE` the width its `NULL`s declare.
