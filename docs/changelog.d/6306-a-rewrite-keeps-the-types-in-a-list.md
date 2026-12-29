### A rewrite that changes a type within a list or a struct isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
that declares a `NULL` of `list<i64>` as one of `list<i32>`. The same held for `list<fp64>` and
`list<fp32>`, for a nested list, for a struct's field, for a `CASE` of such `NULL`s and for a
constant list such as `[1, 2]`. The checker now refuses these plans
([#6306](https://github.com/AlexanderNenninger/sverify/issues/6306)).
