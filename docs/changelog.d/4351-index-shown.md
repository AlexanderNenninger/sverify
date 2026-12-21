### A refused list index is shown as written

A refusal of `l[k]` or `list_extract(l, k)` showed the index SQLGlot had shifted, such as `[10, 20][CAST(1 AS INT) + 0]`. It now shows the index the query wrote ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).
