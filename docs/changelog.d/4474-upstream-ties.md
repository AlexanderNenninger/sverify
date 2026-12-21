### A transform over an open choice upstream is not reported determined

A contracted transform is proved over a placeholder for each contracted input,
so a projection of a `LIMIT` that picks between tied rows was reported
determined, and its incremental view dropped the row order that keeps the
choice. The report now carries the choices its contracted inputs leave open
([#4474](https://github.com/AlexanderNenninger/sverify/issues/4474)).
