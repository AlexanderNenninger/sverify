### A rewrite that changes a type within a list or a struct isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
that declares a `NULL` of `list<i64>` as one of `list<i32>`. The same held for a list or a struct
of doubles, for a nested list or struct, for a constant list such as `[1, 2]`, and for one of two
`NULL`s, in a `CASE` or in two equal subqueries. The checker now refuses these plans
([#6306](https://github.com/AlexanderNenninger/sverify/issues/6306)).
