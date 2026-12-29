### Verifying a query over a wide table is as fast as in 0.12 again

Verifying `describe()` on 100 columns took 3.4 s in 0.13, against 2.5 s in 0.12.2; it now takes 2.4 s, and 6.4 s instead of 9.6 s on 200 columns ([#6485](https://github.com/AlexanderNenninger/sverify/issues/6485)). The checker repeated some work for each column, measure and engine that it now does once: searching the plan for a `FLOAT`, working out the bounds of the columns' doubles, and going over all of the plan's calls. It also looks up a column's description and type faster.
