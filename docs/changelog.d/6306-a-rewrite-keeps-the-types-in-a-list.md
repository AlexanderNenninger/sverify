### A rewrite that changes a type within a list or a struct isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
whose result has a `list<i32>` where the report's query has a `list<i64>`: for a `NULL`, a constant
list, or a list built from constants. The same held for a list or a struct of doubles, for a nested
list and for a struct's field. The checker now refuses these plans. A type within a constant
that the result doesn't hold, such as one under a `COUNT`, may still change.

A confirmed plan now keeps the types that it was proposed with. A `NULL` of `list<i64>` could
come back as one of `i64`
([#6306](https://github.com/AlexanderNenninger/sverify/issues/6306)).
