### A transform with a timestamp or a time is refused on your own SQLite connection

SQLite has no timestamp or time type: it keeps text and compares the text, where one time has several forms. So a transform on a table of your own SQLite connection could return rows that break a proved condition. `y >= 2024-01-01 12:00` was proved and returned `2024-01-01T00:00:00`, since `T` sorts after a space, and Ibis's own `insert` writes that form. The call now raises `UnsupportedError` where the transform, its `requires` or its `ensures` use a timestamp or a time of day, or compute one ([#6982](https://github.com/AlexanderNenninger/sverify/issues/6982)). Dates, numbers and text run as before.

A bound that sverify infers on a date, such as the one for `d + ibis.interval(days=1)`, is now checked on SQLite too. That check failed before with SQLite's own syntax error.
