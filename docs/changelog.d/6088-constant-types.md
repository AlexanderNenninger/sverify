### A rewrite that gives a constant another type isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
that declares another type for a `VALUES` column or a typed `NULL` than the report's query. The
checker now refuses such a plan, and one whose result has a column of another type
([#6088](https://github.com/AlexanderNenninger/sverify/issues/6088)).
