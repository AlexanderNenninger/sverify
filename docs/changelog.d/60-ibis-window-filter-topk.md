### Ibis: filters on window functions, and `topk()`

Sverify now reads a filter on a window function, such as
`t.filter(ibis.row_number().over(group_by="k", order_by="ts") == 0)`, and `topk()`
with its default count. Where one `filter` call has predicates with and without a
window function, those without one are applied first, as Ibis does
([#60](https://github.com/AlexanderNenninger/sverify/issues/60)).
