### A `SUM` within its bounds closes `overflow` under an engine's own profile

A verdict under an engine's own profile reads the row caps in `requires`, as the portable one does:
a value range and `sv.max_rows` that bound a `SUM`, grouped or over a window, leave `overflow`
unreached
([#6826](https://github.com/AlexanderNenninger/sverify/issues/6826)).
