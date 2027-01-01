### `sv.key` is checked on your own Ibis Polars connection

A transform with `sv.key` or an inferred bound stopped there with `Unknown dialect polars`, since Ibis's Polars backend runs no SQL. Both are now checked. A condition that you write as SQL is refused on such a connection, with a message that asks for it in Ibis ([#7031](https://github.com/AlexanderNenninger/sverify/issues/7031)).
