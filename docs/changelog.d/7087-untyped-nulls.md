### Polars: a NULL read out of a struct you build takes the type it meets

On Polars, a NULL that a query read out of a struct or a list of its own was an integer. So `COALESCE(built.p, t.name)`, a comparison, a `CASE` or a list didn't run where the other value was text, though the report said `proved`. The NULL now takes the type of what it meets. `LAG` and `LEAD` of a column of such NULLs run too ([#7087](https://github.com/AlexanderNenninger/sverify/issues/7087)).
