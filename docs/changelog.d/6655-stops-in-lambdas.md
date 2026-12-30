### A route to Polars lists the limits inside a lambda

A run on Polars can stop at a limit of the engine, such as a subnormal divisor or an overflow to infinity. The route lists each such limit (`route.kept_checks`), but left out those inside a lambda unless another column kept one too ([#6655](https://github.com/AlexanderNenninger/sverify/issues/6655)). So `t.l.map(lambda e: ibis.ifelse(e > 0, ibis.literal(1e-300) / e, 0.0))` listed nothing, and its run stopped on an element of 1e-310. It lists the subnormal divisor now. No run gave a wrong value.
