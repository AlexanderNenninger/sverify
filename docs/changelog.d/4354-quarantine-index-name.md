### Quarantine keeps a column named like its row index

A source with `on_violation="quarantine"` sets aside the right rows when the
data already has a column named `__sverify_qi`, in any case. The row index
`sverify` adds now takes a name no column has
([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354)).
