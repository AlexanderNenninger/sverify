### A route suggests only a row cap that meets the tolerance

Where no row cap makes the plan's bound meet a tolerance, `Route.suggested` and the
report's JSON suggest nothing, in place of `max_rows(0)`, which is a condition of its own;
the refusal still says that no cap on the table meets it
([#4951](https://github.com/AlexanderNenninger/sverify/issues/4951)).
