### Checking a plan over a wide table takes less time

`describe()` over a named table of 100 columns took more than a minute to check in 0.12.0: the
checker built its knowledge of the table again at each read of it. It builds it once now. The error
bounds also describe a projection's and an aggregate's input once, not once for each column or
measure. No verdict, bound or route changes
([#5420](https://github.com/AlexanderNenninger/sverify/issues/5420)).
