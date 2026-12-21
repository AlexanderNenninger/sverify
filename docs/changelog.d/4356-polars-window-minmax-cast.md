### Polars keeps the double cast in a window MIN and MAX

A window `MIN` or `MAX` of an integer column cast to double returned the
integers on Polars. It now returns the doubles
([#4356](https://github.com/AlexanderNenninger/sverify/issues/4356)).
