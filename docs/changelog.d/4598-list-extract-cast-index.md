### `list_extract` with a computed index is refused, not read one element too far

The SQL lift read `list_extract(l, CAST(1 AS INT))` as the second element. It now reads every index as `l[i]` does, so a computed index is refused, as `l[CAST(1 AS INT)]` already was ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
