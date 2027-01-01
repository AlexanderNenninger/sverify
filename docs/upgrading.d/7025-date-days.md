### Arithmetic on dates is refused on your own connection where it doesn't count days

A transform called on a table of your own SQLite connection, or of another database that reads them differently, now raises `UnsupportedError` for `d + 1`, `d - e` and a `RANGE 1 PRECEDING` frame over a date ([#7025](https://github.com/AlexanderNenninger/sverify/issues/7025)). Write `t.d + ibis.interval(days=1)` in Ibis or `date_diff('day', e, d)` in SQL, or read the tables into `sv.connect()`.
