### An interval in a `VALUES` list or a list constant is refused by name

`sv.verify` stopped with a raw `TypeError` on SQL such as
`FROM (VALUES (INTERVAL 3 DAY)) v(c)` or `len([INTERVAL 3 DAY])`. It now
raises `Unsupported`, with a rewrite
([#6743](https://github.com/AlexanderNenninger/sverify/issues/6743)).
