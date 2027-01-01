### QUALIFY reads a column named with its table, and refusals show your own SQL

`QUALIFY ROW_NUMBER() OVER (PARTITION BY c.tag ...) = 1` is read where the `SELECT` also has an alias `tag` of another value: `c.tag` is the input's column. It was refused. Beside a `*`, or a second output called `tag`, it still is.

A refusal of a SQL query now shows a function under the name the query gives it, such as `TO_VARCHAR` or `doc:colour`, not the one sverify's parser writes. It names both types where a cast or operator isn't read, as in `gives string from date`, and `ripe IS TRUE` in full ([#6914](https://github.com/AlexanderNenninger/sverify/issues/6914)).
