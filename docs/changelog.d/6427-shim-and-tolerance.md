### A route with a shim shows its tolerance too

A plan with a `MAX` and an `AVG` of doubles needs a shim on Polars, and its average holds only within a bound. The route showed the shim and left out the bound. `Route.lenses` and the route's text have both now; the route's class is still `shim` ([#6427](https://github.com/AlexanderNenninger/sverify/issues/6427)).
