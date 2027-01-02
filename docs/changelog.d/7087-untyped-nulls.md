### Polars: a NULL read out of a struct you build takes the type it meets

On Polars, a NULL that a query read out of a struct or a list of its own was an integer. So `COALESCE(built.p, t.name)`, a comparison, a `CASE` or a list stopped the run where the other value wasn't an integer, and the report had said `proved`. The NULL now takes the type of what it meets, also as a column of a subquery, after a window or in a `UNION ALL`. `LAG` and `LEAD` of such a column take the type of their default ([#7087](https://github.com/AlexanderNenninger/sverify/issues/7087)).

`date_part` and `date_trunc` of such a NULL are refused before the run.
